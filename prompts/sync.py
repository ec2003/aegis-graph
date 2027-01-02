"""Idempotent YAML-to-Langfuse prompt registry sync CLI (WBS 1.2.6).

Validates every `*.yaml` prompt template under `prompts/` against the AegisGraph
prompt schema, computes a deterministic SHA-256 content hash, and either reports
local validation results (`--dry-run`) or idempotently upserts changed prompts to
Langfuse via `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY`, and `LANGFUSE_SECRET_KEY`.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import yaml

ALLOWED_MODEL_ROLES: frozenset[str] = frozenset(
    {
        "LLM_MODEL_FAST",
        "LLM_MODEL_SYNTH",
        "VLM_MODEL",
        "EVAL_JUDGE_MODEL",
    }
)
ALLOWED_MESSAGE_ROLES: frozenset[str] = frozenset({"system", "user", "assistant"})
_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")
_PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")
_REQUIRED_KEYS: frozenset[str] = frozenset(
    {
        "name",
        "version",
        "description",
        "model_role",
        "ontology_version",
        "kv_prefix_ordered",
        "labels",
        "config",
        "variables",
        "messages",
    }
)


class PromptValidationError(ValueError):
    """Raised when a prompt YAML template violates the registry contract."""


@dataclass(frozen=True, slots=True)
class PromptTemplate:
    """Validated, content-hashed prompt template ready for Langfuse upsert."""

    path: Path
    name: str
    version: str
    description: str
    model_role: str
    ontology_version: str
    kv_prefix_ordered: bool
    labels: tuple[str, ...]
    config: dict[str, Any]
    variables: tuple[str, ...]
    messages: tuple[dict[str, str], ...]
    content_sha256: str

    def to_langfuse_payload(self) -> dict[str, Any]:
        """Build the Langfuse `/api/public/v2/prompts` chat prompt creation payload."""
        merged_config = dict(self.config)
        merged_config["aegis_description"] = self.description
        merged_config["aegis_model_role"] = self.model_role
        merged_config["aegis_prompt_version"] = self.version
        merged_config["aegis_ontology_version"] = self.ontology_version
        merged_config["aegis_kv_prefix_ordered"] = self.kv_prefix_ordered
        merged_config["aegis_content_sha256"] = self.content_sha256
        return {
            "type": "chat",
            "name": self.name,
            "prompt": [dict(m) for m in self.messages],
            "labels": list(self.labels),
            "config": merged_config,
        }


@dataclass(frozen=True, slots=True)
class SyncResult:
    """Deterministic per-template sync outcome."""

    name: str
    version: str
    content_sha256: str
    action: str  # "validated" | "unchanged" | "upserted"
    path: str


def compute_content_hash(canonical_data: dict[str, Any]) -> str:
    """Return a deterministic SHA-256 hex digest over normalized prompt content."""
    encoded = json.dumps(canonical_data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def load_and_validate_template(path: Path) -> PromptTemplate:
    """Load, validate, and hash a single YAML prompt template."""
    try:
        raw_text = path.read_text(encoding="utf-8")
        data = yaml.safe_load(raw_text)
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        raise PromptValidationError(f"{path.name}: invalid UTF-8 or YAML: {exc}.") from exc
    if not isinstance(data, dict):
        raise PromptValidationError(f"{path.name}: top-level YAML document must be a mapping.")

    missing = sorted(_REQUIRED_KEYS - set(data.keys()))
    if missing:
        raise PromptValidationError(f"{path.name}: missing required keys: {', '.join(missing)}.")

    name = str(data["name"]).strip()
    if not _NAME_RE.match(name):
        raise PromptValidationError(f"{path.name}: prompt name must be kebab-case, got {name!r}.")

    version = str(data["version"]).strip()
    if not _SEMVER_RE.match(version):
        raise PromptValidationError(f"{path.name}: version must be semver X.Y.Z, got {version!r}.")

    model_role = str(data["model_role"]).strip()
    if model_role not in ALLOWED_MODEL_ROLES:
        allowed = ", ".join(sorted(ALLOWED_MODEL_ROLES))
        raise PromptValidationError(
            f"{path.name}: model_role must be one of ({allowed}), got {model_role!r}."
        )

    kv_prefix_ordered = data["kv_prefix_ordered"]
    if kv_prefix_ordered is not True:
        raise PromptValidationError(
            f"{path.name}: kv_prefix_ordered must be true (TDD §4.3 Layer 3 KV cache ordering)."
        )

    labels_raw = data["labels"]
    if not isinstance(labels_raw, list) or not all(isinstance(x, str) and x for x in labels_raw):
        raise PromptValidationError(f"{path.name}: labels must be a list of non-empty strings.")

    config_raw = data["config"]
    if not isinstance(config_raw, dict):
        raise PromptValidationError(f"{path.name}: config must be a mapping.")

    variables_raw = data["variables"]
    if not isinstance(variables_raw, list) or not all(
        isinstance(v, str) and v.strip() for v in variables_raw
    ):
        raise PromptValidationError(f"{path.name}: variables must be a list of non-empty strings.")
    declared_vars = tuple(v.strip() for v in variables_raw)
    if len(set(declared_vars)) != len(declared_vars):
        raise PromptValidationError(f"{path.name}: duplicate entries in variables.")

    messages_raw = data["messages"]
    if not isinstance(messages_raw, list) or len(messages_raw) < 2:
        raise PromptValidationError(
            f"{path.name}: messages must contain at least system and user entries."
        )
    if messages_raw[0].get("role") != "system":
        raise PromptValidationError(
            f"{path.name}: first message must have role='system' for Layer 3 KV-prefix caching."
        )

    normalized_messages: list[dict[str, str]] = []
    referenced_vars: set[str] = set()
    for idx, entry in enumerate(messages_raw):
        if not isinstance(entry, dict):
            raise PromptValidationError(f"{path.name}: messages[{idx}] must be a mapping.")
        role = str(entry.get("role", "")).strip()
        content = entry.get("content")
        if role not in ALLOWED_MESSAGE_ROLES:
            raise PromptValidationError(
                f"{path.name}: messages[{idx}].role invalid: {role!r}."
            )
        if not isinstance(content, str) or not content.strip():
            raise PromptValidationError(
                f"{path.name}: messages[{idx}].content must be a non-empty string."
            )
        referenced_vars.update(_PLACEHOLDER_RE.findall(content))
        normalized_messages.append({"role": role, "content": content})

    undeclared = sorted(referenced_vars - set(declared_vars))
    unused = sorted(set(declared_vars) - referenced_vars)
    if undeclared:
        raise PromptValidationError(
            f"{path.name}: placeholders not declared in variables: {', '.join(undeclared)}."
        )
    if unused:
        raise PromptValidationError(
            f"{path.name}: declared variables not used in messages: {', '.join(unused)}."
        )

    description_raw = data["description"]
    if not isinstance(description_raw, str) or not description_raw.strip():
        raise PromptValidationError(f"{path.name}: description must be a non-empty string.")
    description = description_raw.strip()

    ontology_version = str(data["ontology_version"]).strip()

    canonical_for_hash = {
        "name": name,
        "version": version,
        "description": description,
        "model_role": model_role,
        "ontology_version": ontology_version,
        "kv_prefix_ordered": True,
        "labels": list(labels_raw),
        "config": config_raw,
        "variables": list(declared_vars),
        "messages": normalized_messages,
    }
    content_hash = compute_content_hash(canonical_for_hash)

    return PromptTemplate(
        path=path,
        name=name,
        version=version,
        description=description,
        model_role=model_role,
        ontology_version=ontology_version,
        kv_prefix_ordered=True,
        labels=tuple(labels_raw),
        config=dict(config_raw),
        variables=declared_vars,
        messages=tuple(normalized_messages),
        content_sha256=content_hash,
    )


def discover_templates(prompts_dir: Path) -> list[PromptTemplate]:
    """Discover, validate, and sort all `*.yaml` prompt templates in `prompts_dir`."""
    yaml_files = sorted(prompts_dir.glob("*.yaml"))
    if not yaml_files:
        raise PromptValidationError(f"No *.yaml prompt templates found in {prompts_dir}.")

    templates: list[PromptTemplate] = []
    seen_names: set[str] = set()
    for yaml_path in yaml_files:
        template = load_and_validate_template(yaml_path)
        if template.name in seen_names:
            raise PromptValidationError(
                f"Duplicate prompt name {template.name!r} in {yaml_path.name}."
            )
        seen_names.add(template.name)
        templates.append(template)
    return templates


def _langfuse_auth_headers(public_key: str, secret_key: str) -> dict[str, str]:
    token = base64.b64encode(f"{public_key}:{secret_key}".encode()).decode("ascii")
    return {
        "Authorization": f"Basic {token}",
        "Content-Type": "application/json",
    }


def sync_prompts(
    prompts_dir: Path,
    *,
    dry_run: bool = False,
    langfuse_host: str | None = None,
    langfuse_public_key: str | None = None,
    langfuse_secret_key: str | None = None,
    http_client: httpx.Client | None = None,
) -> list[SyncResult]:
    """Validate and optionally upsert all templates to Langfuse idempotently."""
    templates = discover_templates(prompts_dir)
    if dry_run:
        return [
            SyncResult(
                name=t.name,
                version=t.version,
                content_sha256=t.content_sha256,
                action="validated",
                path=t.path.name,
            )
            for t in templates
        ]

    host = (langfuse_host if langfuse_host is not None else os.environ.get("LANGFUSE_HOST", ""))
    public_key = (
        langfuse_public_key
        if langfuse_public_key is not None
        else os.environ.get("LANGFUSE_PUBLIC_KEY", "")
    )
    secret_key = (
        langfuse_secret_key
        if langfuse_secret_key is not None
        else os.environ.get("LANGFUSE_SECRET_KEY", "")
    )

    if not host.strip() or not public_key.strip() or not secret_key.strip():
        raise RuntimeError(
            "Live sync requires LANGFUSE_HOST, LANGFUSE_PUBLIC_KEY, and LANGFUSE_SECRET_KEY "
            "environment variables (use --dry-run for offline schema validation)."
        )

    base_url = host.rstrip("/")
    headers = _langfuse_auth_headers(public_key, secret_key)
    owns_client = http_client is None
    client = http_client or httpx.Client(timeout=30.0)
    results: list[SyncResult] = []
    try:
        for template in templates:
            get_resp = client.get(
                f"{base_url}/api/public/v2/prompts/{template.name}",
                headers=headers,
            )
            remote_hash: str | None = None
            if get_resp.status_code == 200:
                remote_body = get_resp.json()
                remote_config = remote_body.get("config") or {}
                if isinstance(remote_config, dict):
                    remote_hash = remote_config.get("aegis_content_sha256")
            elif get_resp.status_code != 404:
                get_resp.raise_for_status()

            if remote_hash == template.content_sha256:
                results.append(
                    SyncResult(
                        name=template.name,
                        version=template.version,
                        content_sha256=template.content_sha256,
                        action="unchanged",
                        path=template.path.name,
                    )
                )
                continue

            post_resp = client.post(
                f"{base_url}/api/public/v2/prompts",
                headers=headers,
                json=template.to_langfuse_payload(),
            )
            post_resp.raise_for_status()
            results.append(
                SyncResult(
                    name=template.name,
                    version=template.version,
                    content_sha256=template.content_sha256,
                    action="upserted",
                    path=template.path.name,
                )
            )
    finally:
        if owns_client:
            client.close()

    return results


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for `prompts/sync.py`."""
    parser = argparse.ArgumentParser(
        description="Validate and idempotently sync AegisGraph YAML prompts to Langfuse."
    )
    parser.add_argument(
        "--dir",
        type=Path,
        default=Path(__file__).resolve().parent,
        help="Directory containing versioned *.yaml prompt templates.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate schema and compute content hashes locally without contacting Langfuse.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit machine-readable JSON summary.",
    )
    args = parser.parse_args(argv)

    try:
        results = sync_prompts(args.dir, dry_run=args.dry_run)
    except (PromptValidationError, RuntimeError, httpx.HTTPError) as exc:
        print(f"prompts/sync.py: ERROR: {exc}", file=sys.stderr)
        return 1

    if args.as_json:
        payload = [
            {
                "name": r.name,
                "version": r.version,
                "content_sha256": r.content_sha256,
                "action": r.action,
                "path": r.path,
            }
            for r in results
        ]
        print(json.dumps(payload, indent=2))
    else:
        mode = "DRY-RUN" if args.dry_run else "SYNC"
        for r in results:
            print(f"[{mode}] {r.action:9s} {r.name} v{r.version} ({r.content_sha256[:12]})")
        print(f"prompts/sync.py: PASS ({len(results)} templates)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
