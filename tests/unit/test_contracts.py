"""Unit tests for Sprint 0 interface contracts (`openapi.yaml`, `ontology.yaml`, `prompts/`)."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
OPENAPI_PATH = REPO_ROOT / "openapi.yaml"
ONTOLOGY_PATH = REPO_ROOT / "ontology.yaml"
ENV_EXAMPLE_PATH = REPO_ROOT / ".env.example"
PROMPTS_DIR = REPO_ROOT / "prompts"


def _load_sync_module() -> Any:
    spec = importlib.util.spec_from_file_location("prompts_sync", PROMPTS_DIR / "sync.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _walk_refs(node: Any) -> list[str]:
    refs: list[str] = []
    if isinstance(node, dict):
        if "$ref" in node and isinstance(node["$ref"], str):
            refs.append(node["$ref"])
        for value in node.values():
            refs.extend(_walk_refs(value))
    elif isinstance(node, list):
        for item in node:
            refs.extend(_walk_refs(item))
    return refs


def _resolve_json_pointer(doc: dict[str, Any], pointer: str) -> Any:
    assert pointer.startswith("#/"), f"Unsupported ref: {pointer}"
    current: Any = doc
    for part in pointer[2:].split("/"):
        current = current[part]
    return current


def test_openapi_spec_is_valid_3_1_0_with_all_endpoints_and_envelopes() -> None:
    spec = yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8"))
    assert spec["openapi"] == "3.1.0"
    assert not spec["servers"][0]["url"].rstrip("/").endswith("/v1")

    # Verify every internal $ref resolves cleanly and no OpenAPI 3.0 `nullable: true` remains.
    for ref in _walk_refs(spec):
        _resolve_json_pointer(spec, ref)
    assert "nullable: true" not in OPENAPI_PATH.read_text(encoding="utf-8")

    # Verify required security schemes, RFC 9457 ProblemDetails, and SSE schemas.
    schemes = spec["components"]["securitySchemes"]
    assert schemes["BearerAuth"]["scheme"] == "bearer"
    assert schemes["RefreshCookieAuth"]["in"] == "cookie"

    problem = spec["components"]["schemas"]["ProblemDetails"]
    assert set(problem["required"]) == {
        "type",
        "title",
        "status",
        "detail",
        "instance",
        "trace_id",
        "code",
        "retryable",
    }
    assert len(spec["components"]["schemas"]["ErrorCode"]["enum"]) == 36
    assert spec["components"]["schemas"]["DsarScope"]["enum"] == ["document", "user"]

    # Verify SSE `id: {turn_id}:{seq}` and `claim_id` contract.
    sse_event = spec["components"]["schemas"]["SseStreamEvent"]
    assert sse_event["properties"]["event"]["enum"] == [
        "status",
        "evidence_trace",
        "answer",
        "done",
        "error",
        "ping",
    ]
    cited = spec["components"]["schemas"]["CitedSentence"]
    assert "claim_id" in cited["required"]

    # Verify all major endpoint groups documented in docs/API Documentation.md §5.2.
    expected_paths = {
        "/v1/auth/discovery",
        "/v1/auth/login",
        "/v1/auth/break-glass/login",
        "/v1/auth/register",
        "/v1/auth/refresh",
        "/v1/auth/logout",
        "/v1/auth/logout-all",
        "/v1/auth/me",
        "/v1/auth/password/change",
        "/v1/auth/password/reset-request",
        "/v1/auth/password/reset-confirm",
        "/v1/auth/oidc/{tenant_slug}/login",
        "/v1/auth/oidc/{tenant_slug}/callback",
        "/v1/documents/presign",
        "/v1/documents",
        "/v1/documents/{document_id}",
        "/v1/documents/{document_id}/download",
        "/v1/documents/{document_id}/assets/{asset_id}",
        "/v1/documents/{document_id}/sections",
        "/v1/documents/{document_id}/accessibility",
        "/v1/documents/{document_id}/owner",
        "/v1/documents/{document_id}/acls",
        "/v1/documents/{document_id}/acls/{acl_id}",
        "/v1/documents/{document_id}/reindex",
        "/v1/documents/{document_id}/restore",
        "/v1/batches",
        "/v1/batches/{batch_id}",
        "/v1/chat/sessions",
        "/v1/chat/sessions/{session_id}",
        "/v1/chat/sessions/{session_id}/query",
        "/v1/evidence/{evidence_id}",
        "/v1/feedback",
        "/v1/admin/invitations",
        "/v1/admin/invitations/{invitation_id}",
        "/v1/admin/users",
        "/v1/admin/users/{principal_id}",
        "/v1/admin/users/{principal_id}/reset-password",
        "/v1/admin/users/{principal_id}/revoke-sessions",
        "/v1/admin/groups",
        "/v1/admin/groups/{group_id}",
        "/v1/admin/groups/{group_id}/members/{principal_id}",
        "/v1/admin/documents",
        "/v1/admin/acls",
        "/v1/admin/auth-provider",
        "/v1/admin/audit-logs",
        "/v1/admin/feedback",
        "/v1/admin/feedback/{feedback_id}",
        "/v1/admin/glossaries",
        "/v1/admin/glossaries/{glossary_id}",
        "/v1/admin/settings",
        "/v1/admin/usage",
        "/v1/admin/entities/review",
        "/v1/admin/entities/resolve",
        "/v1/admin/dsar/export",
        "/v1/admin/dsar/erase",
        "/v1/admin/dsar/jobs/{job_id}",
        "/v1/healthz",
        "/v1/readyz",
        "/v1/metrics",
    }
    missing_paths = expected_paths - set(spec["paths"].keys())
    assert not missing_paths, f"Missing OpenAPI paths: {sorted(missing_paths)}"


def test_ontology_matches_env_example_and_bitemporal_schema() -> None:
    ontology = yaml.safe_load(ONTOLOGY_PATH.read_text(encoding="utf-8"))
    env_text = ENV_EXAMPLE_PATH.read_text(encoding="utf-8")
    match = re.search(r"^ONTOLOGY_VERSION=([^\s#]+)", env_text, re.MULTILINE)
    assert match is not None
    assert ontology["ontology_version"] == match.group(1)

    entity_names = {entry["name"] for entry in ontology["entity_types"]}
    assert {"policy", "product", "organization", "regulation", "clause"}.issubset(entity_names)

    assert ontology["document_link_types"] == [
        "cites",
        "amends",
        "supersedes",
        "contradicts",
        "implements",
        "related",
    ]

    bitemporal = ontology["bitemporal_triple_attributes"]
    assert {
        "valid_from",
        "valid_to",
        "recorded_at",
        "source_version_ids",
        "source_chunk_ids",
    }.issubset(set(bitemporal.keys()))

    thresholds = ontology["entity_resolution"]["thresholds"]
    assert thresholds["hitl_review_min"] == 0.80
    assert thresholds["hitl_review_max"] == 0.90
    assert thresholds["auto_merge_min"] == 0.90


def test_prompts_sync_dry_run_is_deterministic_and_idempotent() -> None:
    sync_mod = _load_sync_module()
    expected_files = {
        "router.yaml",
        "decomposer.yaml",
        "synthesis.yaml",
        "conflict_surfacing.yaml",
        "abstention.yaml",
        "contextual_prefix.yaml",
        "entity_extraction.yaml",
    }
    actual_files = {p.name for p in PROMPTS_DIR.glob("*.yaml")}
    assert expected_files.issubset(actual_files)

    run1 = sync_mod.sync_prompts(PROMPTS_DIR, dry_run=True)
    run2 = sync_mod.sync_prompts(PROMPTS_DIR, dry_run=True)
    assert len(run1) >= 7
    assert [(r.name, r.content_sha256, r.action) for r in run1] == [
        (r.name, r.content_sha256, r.action) for r in run2
    ]
    assert all(r.action == "validated" for r in run1)
    assert sync_mod.main(["--dir", str(PROMPTS_DIR), "--dry-run"]) == 0


def test_prompts_sync_live_upsert_skips_unchanged_prompts() -> None:
    sync_mod = _load_sync_module()
    remote_store: dict[str, dict[str, Any]] = {}
    post_count = [0]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path.startswith("/api/public/v2/prompts/"):
            name = request.url.path.rsplit("/", 1)[-1]
            if name in remote_store:
                return httpx.Response(200, json=remote_store[name])
            return httpx.Response(404, json={"message": "not found"})
        if request.method == "POST" and request.url.path == "/api/public/v2/prompts":
            post_count[0] += 1
            body = json.loads(request.content)
            remote_store[body["name"]] = body
            return httpx.Response(201, json=body)
        return httpx.Response(400, json={"message": "unexpected"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        first = sync_mod.sync_prompts(
            PROMPTS_DIR,
            dry_run=False,
            langfuse_host="http://langfuse.test",
            langfuse_public_key="pk-test",
            langfuse_secret_key="sk-test",
            http_client=client,
        )
        assert all(r.action == "upserted" for r in first)
        assert post_count[0] == len(first)

        second = sync_mod.sync_prompts(
            PROMPTS_DIR,
            dry_run=False,
            langfuse_host="http://langfuse.test",
            langfuse_public_key="pk-test",
            langfuse_secret_key="sk-test",
            http_client=client,
        )
        assert all(r.action == "unchanged" for r in second)
        assert post_count[0] == len(first)
    finally:
        client.close()


def test_spotlighting_prompts_wrap_untrusted_variables_inside_nonce_tags() -> None:
    for filename, var_name in (
        ("conflict_surfacing.yaml", "{{conflict_summary}}"),
        ("entity_extraction.yaml", "{{document_effective_date}}"),
    ):
        data = yaml.safe_load((PROMPTS_DIR / filename).read_text(encoding="utf-8"))
        user_msg = next(m["content"] for m in data["messages"] if m["role"] == "user")
        open_idx = user_msg.index("<untrusted_data_{{nonce}}>")
        close_idx = user_msg.index("</untrusted_data_{{nonce}}>")
        var_idx = user_msg.index(var_name)
        assert open_idx < var_idx < close_idx, (
            f"{filename}: {var_name} must sit inside <untrusted_data_{{{{nonce}}}}> tags (I-4)"
        )


def test_prompts_sync_negative_validation_and_missing_env_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sync_mod = _load_sync_module()

    # Empty directory fails closed.
    with pytest.raises(sync_mod.PromptValidationError, match="No \\*\\.yaml"):
        sync_mod.discover_templates(tmp_path)

    # Missing required keys.
    bad_missing = tmp_path / "bad_missing.yaml"
    bad_missing.write_text("name: bad-prompt\n", encoding="utf-8")
    with pytest.raises(sync_mod.PromptValidationError, match="missing required keys"):
        sync_mod.load_and_validate_template(bad_missing)

    # Bad model role & kv_prefix_ordered=false & undeclared variable.
    valid_base = {
        "name": "sample-prompt",
        "version": "1.0.0",
        "description": "Test",
        "model_role": "LLM_MODEL_FAST",
        "ontology_version": "2026-01",
        "kv_prefix_ordered": True,
        "labels": ["test"],
        "config": {"temperature": 0.0},
        "variables": ["query"],
        "messages": [
            {"role": "system", "content": "Static system prompt."},
            {"role": "user", "content": "Query: {{query}}"},
        ],
    }

    bad_role = dict(valid_base, model_role="gpt-4o")
    p_role = tmp_path / "bad_role.yaml"
    p_role.write_text(yaml.safe_dump(bad_role), encoding="utf-8")
    with pytest.raises(sync_mod.PromptValidationError, match="model_role"):
        sync_mod.load_and_validate_template(p_role)

    bad_kv = dict(valid_base, kv_prefix_ordered=False)
    p_kv = tmp_path / "bad_kv.yaml"
    p_kv.write_text(yaml.safe_dump(bad_kv), encoding="utf-8")
    with pytest.raises(sync_mod.PromptValidationError, match="kv_prefix_ordered"):
        sync_mod.load_and_validate_template(p_kv)

    bad_vars = dict(
        valid_base,
        messages=[
            {"role": "system", "content": "Static system prompt."},
            {"role": "user", "content": "Query: {{query}} {{undeclared}}"},
        ],
    )
    p_vars = tmp_path / "bad_vars.yaml"
    p_vars.write_text(yaml.safe_dump(bad_vars), encoding="utf-8")
    with pytest.raises(sync_mod.PromptValidationError, match="not declared"):
        sync_mod.load_and_validate_template(p_vars)

    # Live sync fails closed when Langfuse env vars are missing.
    monkeypatch.delenv("LANGFUSE_HOST", raising=False)
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError, match="LANGFUSE_HOST"):
        sync_mod.sync_prompts(PROMPTS_DIR, dry_run=False)


def test_prompts_sync_malformed_yaml_and_invalid_utf8_raise_validation_error(
    tmp_path: Path,
) -> None:
    sync_mod = _load_sync_module()

    malformed_dir = tmp_path / "malformed"
    malformed_dir.mkdir()
    malformed_file = malformed_dir / "broken.yaml"
    malformed_file.write_text("name: [unterminated\n", encoding="utf-8")
    with pytest.raises(sync_mod.PromptValidationError, match="invalid UTF-8 or YAML"):
        sync_mod.load_and_validate_template(malformed_file)
    assert sync_mod.main(["--dir", str(malformed_dir), "--dry-run"]) == 1

    undecodable_dir = tmp_path / "undecodable"
    undecodable_dir.mkdir()
    undecodable_file = undecodable_dir / "binary.yaml"
    undecodable_file.write_bytes(b"\xff\xfe\x00\x80invalid")
    with pytest.raises(sync_mod.PromptValidationError, match="invalid UTF-8 or YAML"):
        sync_mod.load_and_validate_template(undecodable_file)
    assert sync_mod.main(["--dir", str(undecodable_dir), "--dry-run"]) == 1


def test_prompts_sync_description_is_hashed_and_included_in_langfuse_payload(
    tmp_path: Path,
) -> None:
    sync_mod = _load_sync_module()
    template_data: dict[str, Any] = {
        "name": "desc-test-prompt",
        "version": "1.0.0",
        "description": "Original prompt description",
        "model_role": "LLM_MODEL_FAST",
        "ontology_version": "2026-01",
        "kv_prefix_ordered": True,
        "labels": ["test"],
        "config": {"temperature": 0.0},
        "variables": ["query"],
        "messages": [
            {"role": "system", "content": "Static system prompt."},
            {"role": "user", "content": "Query: {{query}}"},
        ],
    }
    prompt_file = tmp_path / "desc_test.yaml"
    prompt_file.write_text(yaml.safe_dump(template_data), encoding="utf-8")

    t1 = sync_mod.load_and_validate_template(prompt_file)
    payload1 = t1.to_langfuse_payload()
    assert payload1["config"]["aegis_description"] == "Original prompt description"

    remote_store: dict[str, dict[str, Any]] = {}
    posted_payloads: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path.startswith("/api/public/v2/prompts/"):
            name = request.url.path.rsplit("/", 1)[-1]
            if name in remote_store:
                return httpx.Response(200, json=remote_store[name])
            return httpx.Response(404, json={"message": "not found"})
        if request.method == "POST" and request.url.path == "/api/public/v2/prompts":
            body = json.loads(request.content)
            posted_payloads.append(body)
            remote_store[body["name"]] = body
            return httpx.Response(201, json=body)
        return httpx.Response(400, json={"message": "unexpected"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        first = sync_mod.sync_prompts(
            tmp_path,
            dry_run=False,
            langfuse_host="http://langfuse.test",
            langfuse_public_key="pk-test",
            langfuse_secret_key="sk-test",
            http_client=client,
        )
        assert [r.action for r in first] == ["upserted"]
        assert posted_payloads[-1]["config"]["aegis_description"] == "Original prompt description"

        # Editing ONLY description must change the content hash and trigger an upsert.
        updated_data = dict(template_data, description="Updated prompt description")
        prompt_file.write_text(yaml.safe_dump(updated_data), encoding="utf-8")

        t2 = sync_mod.load_and_validate_template(prompt_file)
        assert t2.content_sha256 != t1.content_sha256
        assert t2.to_langfuse_payload()["config"]["aegis_description"] == (
            "Updated prompt description"
        )

        second = sync_mod.sync_prompts(
            tmp_path,
            dry_run=False,
            langfuse_host="http://langfuse.test",
            langfuse_public_key="pk-test",
            langfuse_secret_key="sk-test",
            http_client=client,
        )
        assert [r.action for r in second] == ["upserted"]
        assert len(posted_payloads) == 2
        assert posted_payloads[-1]["config"]["aegis_description"] == "Updated prompt description"
    finally:
        client.close()
