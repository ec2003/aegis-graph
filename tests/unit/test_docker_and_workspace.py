"""Sprint 0 unit tests for Docker isolation, Compose topology, K8s manifests, and workspaces.

Designed to run both under stdlib `unittest` (before `uv sync`) and under `pytest`.
"""

from __future__ import annotations

import importlib.util
import json
import re
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]

BANNED_API_ML_PATTERNS: tuple[str, ...] = (
    "torch",
    "transformers",
    "sentence-transformers",
    "spacy",
    "presidio",
    "docling",
    "onnxruntime",
    "en_core_web",
    "bge-reranker",
    "deberta",
)

BANNED_WORKER_NER_PATTERNS: tuple[str, ...] = (
    "presidio",
    "presidio-analyzer",
    "presidio-anonymizer",
    "spacy",
    "en_core_web",
    "en-core-web",
)

FORBIDDEN_CLAMAV_ENV_KEYS: tuple[str, ...] = (
    "DATABASE_URL",
    "DATABASE_OUTBOX_URL",
    "DATABASE_ADMIN_URL",
    "NEO4J_URI",
    "NEO4J_PASSWORD",
    "REDIS_URL",
    "REDIS_AUTH_URL",
    "S3_ACCESS_KEY",
    "S3_SECRET_KEY",
    "KMS_ENDPOINT",
    "LLM_API_KEY",
    "JWT_LOCAL_PRIVATE_KEY_PEM",
)


def _strip_comments(text: str) -> str:
    return "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith("#")
    )


def _extract_compose_services_fallback(text: str) -> dict[str, str]:
    """Minimal indentation-based extractor for top-level `services:` blocks without PyYAML."""
    services: dict[str, list[str]] = {}
    in_services = False
    current_service: str | None = None
    for line in text.splitlines():
        if re.match(r"^services:\s*$", line):
            in_services = True
            current_service = None
            continue
        if in_services and re.match(r"^[A-Za-z0-9_-]+:", line):
            break
        if not in_services:
            continue
        if line.lstrip().startswith("#"):
            continue
        svc_match = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
        if svc_match:
            current_service = svc_match.group(1)
            services[current_service] = []
        elif current_service is not None:
            services[current_service].append(line)
    return {name: "\n".join(lines) for name, lines in services.items()}


def _load_compose_data() -> dict[str, Any] | None:
    compose_text = (REPO_ROOT / "docker" / "docker-compose.yml").read_text(encoding="utf-8")
    try:
        import yaml
    except ModuleNotFoundError:
        return None
    loaded = yaml.safe_load(compose_text)
    assert isinstance(loaded, dict)
    return loaded


def _load_module_from_path(module_name: str, file_path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(module_name, file_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestDockerIsolation(unittest.TestCase):
    """Verify Dockerfile.api, Dockerfile.inference, and Dockerfile.worker security boundaries."""

    def test_dockerfile_api_zero_ml_weights_and_non_root(self) -> None:
        dockerfile_path = REPO_ROOT / "docker" / "Dockerfile.api"
        self.assertTrue(dockerfile_path.is_file(), "docker/Dockerfile.api must exist")
        raw_text = dockerfile_path.read_text(encoding="utf-8")
        body = _strip_comments(raw_text).lower()

        for banned in BANNED_API_ML_PATTERNS:
            self.assertIsNone(
                re.search(rf"\b{re.escape(banned)}\b", raw_text.lower()),
                f"Dockerfile.api must not reference ML weight/package {banned!r}",
            )

        user_lines = [
            line.strip()
            for line in body.splitlines()
            if line.strip().startswith("user ")
        ]
        self.assertTrue(user_lines, "Dockerfile.api must set a non-root USER")
        self.assertFalse(
            any(line in {"user root", "user 0", "user 0:0"} for line in user_lines),
            f"Dockerfile.api must not run as root: {user_lines}",
        )
        self.assertIn("/v1/healthz", raw_text)

    def test_dockerfile_worker_zero_presidio_and_non_root(self) -> None:
        dockerfile_path = REPO_ROOT / "docker" / "Dockerfile.worker"
        self.assertTrue(dockerfile_path.is_file(), "docker/Dockerfile.worker must exist")
        raw_text = dockerfile_path.read_text(encoding="utf-8")
        body = _strip_comments(raw_text).lower()

        for banned in BANNED_WORKER_NER_PATTERNS:
            self.assertIsNone(
                re.search(rf"\b{re.escape(banned)}\b", raw_text.lower()),
                f"Dockerfile.worker must not contain local Presidio/spaCy package {banned!r}",
            )

        user_lines = [
            line.strip()
            for line in body.splitlines()
            if line.strip().startswith("user ")
        ]
        self.assertTrue(user_lines, "Dockerfile.worker must set a non-root USER")
        self.assertFalse(
            any(line in {"user root", "user 0", "user 0:0"} for line in user_lines),
            f"Dockerfile.worker must not run as root: {user_lines}",
        )
        self.assertIn("WORKER_QUEUE", raw_text)

    def test_dockerfile_inference_pins_and_non_root(self) -> None:
        dockerfile_path = REPO_ROOT / "docker" / "Dockerfile.inference"
        self.assertTrue(dockerfile_path.is_file(), "docker/Dockerfile.inference must exist")
        raw_text = dockerfile_path.read_text(encoding="utf-8")
        body = _strip_comments(raw_text).lower()

        for required_var in (
            "ML_INFERENCE_PORT",
            "PRESIDIO_SPACY_MODEL",
            "RERANKER_MODEL",
            "NLI_MODEL",
            "/internal/v1/health",
        ):
            self.assertIn(required_var, raw_text)

        user_lines = [
            line.strip()
            for line in body.splitlines()
            if line.strip().startswith("user ")
        ]
        self.assertTrue(user_lines, "Dockerfile.inference must set a non-root USER")
        self.assertFalse(
            any(line in {"user root", "user 0", "user 0:0"} for line in user_lines),
        )


class TestDockerComposeTopology(unittest.TestCase):
    """Verify split Redis, isolated quarantine-clamav, and split worker blast radius."""

    def test_compose_required_services_and_split_redis(self) -> None:
        compose_path = REPO_ROOT / "docker" / "docker-compose.yml"
        self.assertTrue(compose_path.is_file(), "docker/docker-compose.yml must exist")
        compose_text = compose_path.read_text(encoding="utf-8")
        compose_data = _load_compose_data()

        required_services = (
            "postgres",
            "neo4j",
            "redis-cache",
            "redis-auth",
            "minio",
            "quarantine-clamav",
            "mailpit",
            "langfuse",
            "rag-api",
            "rag-ml-inference",
            "rag-worker-ingest",
            "rag-worker-outbox",
            "web",
        )

        if compose_data is not None:
            services = compose_data["services"]
            for svc_name in required_services:
                self.assertIn(svc_name, services, f"Missing service {svc_name!r} in compose")

            # Split Redis: cache uses volatile-lru; auth uses noeviction + AOF.
            cache_serialized = json.dumps(services["redis-cache"])
            self.assertIn("volatile-lru", cache_serialized)
            self.assertNotIn("noeviction", cache_serialized)

            auth_cmd = " ".join(str(x) for x in services["redis-auth"].get("command", []))
            self.assertIn("--maxmemory-policy noeviction", auth_cmd)
            self.assertIn("--appendonly yes", auth_cmd)
            self.assertIn("--appendfsync everysec", auth_cmd)

            # Isolated quarantine-clamav: quarantine-net only, zero DB/S3/Redis/KMS/LLM secrets.
            clamav = services["quarantine-clamav"]
            self.assertEqual(clamav.get("networks"), ["quarantine-net"])
            clamav_env = clamav.get("environment", {})
            if isinstance(clamav_env, dict):
                clamav_keys = set(clamav_env.keys())
            else:
                clamav_keys = {str(item).split("=", 1)[0] for item in clamav_env}
            for forbidden in FORBIDDEN_CLAMAV_ENV_KEYS:
                self.assertNotIn(forbidden, clamav_keys)

            # Split worker blast radius: ingest vs outbox.
            ingest = services["rag-worker-ingest"]
            outbox = services["rag-worker-outbox"]
            self.assertEqual(ingest["environment"]["WORKER_QUEUE"], "queue_heavy")
            self.assertIn("DATABASE_URL", ingest["environment"])
            self.assertNotIn("DATABASE_OUTBOX_URL", ingest["environment"])
            self.assertNotIn("REDIS_AUTH_URL", ingest["environment"])
            self.assertNotIn("auth-net", ingest.get("networks", []))

            self.assertEqual(outbox["environment"]["WORKER_QUEUE"], "queue_fast")
            self.assertIn("DATABASE_OUTBOX_URL", outbox["environment"])
            self.assertIn("REDIS_AUTH_URL", outbox["environment"])
            self.assertNotIn("DATABASE_URL", outbox["environment"])
            self.assertNotIn("CLAMAV_HOST", outbox["environment"])
            self.assertNotIn("quarantine-net", outbox.get("networks", []))
        else:
            blocks = _extract_compose_services_fallback(compose_text)
            for svc_name in required_services:
                self.assertIn(svc_name, blocks, f"Missing service {svc_name!r} in compose")

            self.assertIn("volatile-lru", blocks["redis-cache"])
            self.assertNotIn("noeviction", blocks["redis-cache"])

            self.assertIn("--appendonly", blocks["redis-auth"])
            self.assertIn('"yes"', blocks["redis-auth"])
            self.assertIn("noeviction", blocks["redis-auth"])
            self.assertIn("everysec", blocks["redis-auth"])

            clamav_block = blocks["quarantine-clamav"]
            self.assertIn("- quarantine-net", clamav_block)
            for net in ("data-net", "auth-net", "frontend-net", "inference-net"):
                self.assertNotIn(net, clamav_block)
            for forbidden in FORBIDDEN_CLAMAV_ENV_KEYS:
                self.assertNotIn(f"{forbidden}:", clamav_block)

            ingest_block = blocks["rag-worker-ingest"]
            self.assertIn("WORKER_QUEUE: queue_heavy", ingest_block)
            self.assertIn("DATABASE_URL:", ingest_block)
            self.assertNotIn("DATABASE_OUTBOX_URL:", ingest_block)
            self.assertNotIn("REDIS_AUTH_URL:", ingest_block)
            self.assertNotIn("- auth-net", ingest_block)

            outbox_block = blocks["rag-worker-outbox"]
            self.assertIn("WORKER_QUEUE: queue_fast", outbox_block)
            self.assertIn("DATABASE_OUTBOX_URL:", outbox_block)
            self.assertIn("REDIS_AUTH_URL:", outbox_block)
            self.assertNotIn("DATABASE_URL:", outbox_block)
            self.assertNotIn("CLAMAV_HOST:", outbox_block)
            self.assertNotIn("- quarantine-net", outbox_block)

    def test_compose_loopback_ports_and_internal_networks(self) -> None:
        compose_path = REPO_ROOT / "docker" / "docker-compose.yml"
        compose_text = compose_path.read_text(encoding="utf-8")
        compose_data = _load_compose_data()

        loopback_only_services = (
            "postgres",
            "neo4j",
            "redis-cache",
            "redis-auth",
            "minio",
            "quarantine-clamav",
            "mailpit",
            "langfuse",
            "rag-ml-inference",
            "rag-api",
            "web",
        )

        if compose_data is not None:
            services = compose_data["services"]
            for svc_name in loopback_only_services:
                ports = services[svc_name].get("ports", [])
                self.assertTrue(ports, f"{svc_name!r} must publish explicit loopback ports")
                for mapping in ports:
                    self.assertTrue(
                        str(mapping).startswith("127.0.0.1:"),
                        f"{svc_name!r} port {mapping!r} must bind to 127.0.0.1",
                    )

            for svc_name, svc_cfg in services.items():
                for mapping in svc_cfg.get("ports", []):
                    self.assertTrue(
                        str(mapping).startswith("127.0.0.1:"),
                        f"{svc_name!r} port {mapping!r} must bind to 127.0.0.1",
                    )

            networks = compose_data["networks"]
            self.assertIs(networks["inference-net"].get("internal"), True)
            self.assertIs(networks["auth-net"].get("internal"), True)
            self.assertFalse(networks["quarantine-net"].get("internal", False))

            self.assertEqual(services["rag-ml-inference"].get("networks"), ["inference-net"])
            self.assertEqual(services["redis-auth"].get("networks"), ["auth-net"])
        else:
            blocks = _extract_compose_services_fallback(compose_text)
            for svc_name in loopback_only_services:
                self.assertIn("127.0.0.1:", blocks[svc_name])
            self.assertIn("auth-net:\n    driver: bridge\n    internal: true", compose_text)
            self.assertIn("inference-net:\n    driver: bridge\n    internal: true", compose_text)

        # Verify compose comments accurately document freshclam local egress vs K8s NetPol.
        self.assertIn("quarantine-clamav-netpol", compose_text)
        self.assertIn("freshclam", compose_text)
        self.assertNotIn("Strictly isolated on quarantine-net", compose_text)


class TestWorkspaceAndInfraSkeletons(unittest.TestCase):
    """Verify §6.1 workspace skeletons, Celery bulkheads, K8s policies, and CI workflow."""

    def test_required_workspace_files_exist(self) -> None:
        expected_paths = (
            "apps/api/pyproject.toml",
            "apps/api/__init__.py",
            "apps/api/main.py",
            "apps/api/middleware.py",
            "apps/api/sse.py",
            "apps/api/routers/__init__.py",
            "apps/api/routers/health.py",
            "apps/ml-inference/pyproject.toml",
            "apps/ml-inference/main.py",
            "apps/ml-inference/models.py",
            "apps/worker/pyproject.toml",
            "apps/worker/__init__.py",
            "apps/worker/celery_app.py",
            "apps/worker/tasks/__init__.py",
            "apps/worker/parsers/__init__.py",
            "apps/web/package.json",
            "apps/web/vite.config.ts",
            "apps/web/tsconfig.json",
            "apps/web/index.html",
            "apps/web/src/main.tsx",
            "apps/web/src/App.tsx",
            "apps/web/playwright.config.ts",
            "apps/web/tests/e2e/smoke.spec.ts",
            "apps/web/Dockerfile",
            "apps/web/nginx.conf",
            "infra/README.md",
            "infra/k8s/base/kustomization.yaml",
            "infra/k8s/base/namespace.yaml",
            "infra/k8s/base/rag-api.yaml",
            "infra/k8s/base/rag-ml-inference.yaml",
            "infra/k8s/base/rag-worker-ingest.yaml",
            "infra/k8s/base/rag-worker-outbox.yaml",
            "infra/k8s/base/quarantine-clamav.yaml",
            "infra/k8s/base/network-policies.yaml",
            ".github/workflows/ci-cd.yml",
        )
        for rel_path in expected_paths:
            self.assertTrue((REPO_ROOT / rel_path).is_file(), f"Missing expected file: {rel_path}")

    def test_workspace_pyprojects_enforce_ml_isolation(self) -> None:
        api_pyproject = (
            REPO_ROOT / "apps" / "api" / "pyproject.toml"
        ).read_text(encoding="utf-8")
        for banned in BANNED_API_ML_PATTERNS:
            self.assertNotIn(banned, api_pyproject.lower())

        worker_pyproject = (REPO_ROOT / "apps" / "worker" / "pyproject.toml").read_text(
            encoding="utf-8"
        )
        for banned in BANNED_WORKER_NER_PATTERNS:
            self.assertNotIn(banned, worker_pyproject.lower())

    def test_celery_app_configures_bulkheads_and_acks_late(self) -> None:
        from worker.celery_app import (
            QUEUE_FAST,
            QUEUE_HEAVY,
            TASK_ROUTES,
            build_celery_config,
            create_celery_app,
        )

        cfg = build_celery_config(
            broker_url="redis://broker.test:6379/1",
            result_backend="redis://broker.test:6379/2",
        )
        self.assertEqual(cfg["broker_url"], "redis://broker.test:6379/1")
        self.assertEqual(cfg["result_backend"], "redis://broker.test:6379/2")
        self.assertEqual(cfg["task_default_queue"], QUEUE_FAST)
        queue_names = {q.name for q in cfg["task_queues"]}
        self.assertEqual(queue_names, {QUEUE_HEAVY, QUEUE_FAST})
        self.assertEqual(TASK_ROUTES["worker.tasks.quarantine.*"]["queue"], QUEUE_HEAVY)
        self.assertEqual(TASK_ROUTES["worker.tasks.ingest.*"]["queue"], QUEUE_HEAVY)
        self.assertEqual(TASK_ROUTES["worker.tasks.outbox_relay.*"]["queue"], QUEUE_FAST)
        self.assertEqual(TASK_ROUTES["worker.tasks.dsar_purge.*"]["queue"], QUEUE_FAST)
        self.assertEqual(TASK_ROUTES["worker.tasks.acl_expiry.*"]["queue"], QUEUE_FAST)
        self.assertEqual(TASK_ROUTES["worker.tasks.community_summary.*"]["queue"], QUEUE_FAST)
        self.assertTrue(cfg["task_acks_late"])
        self.assertTrue(cfg["task_reject_on_worker_lost"])
        self.assertEqual(cfg["worker_prefetch_multiplier"], 1)
        self.assertEqual(cfg["task_serializer"], "json")
        self.assertEqual(cfg["accept_content"], ["json"])

        app = create_celery_app(
            broker_url="redis://broker.test:6379/1",
            result_backend="redis://broker.test:6379/2",
        )
        self.assertEqual(app.conf.broker_url, "redis://broker.test:6379/1")
        self.assertTrue(app.conf.task_acks_late)

    def test_api_sse_and_trace_middleware_helpers(self) -> None:
        sse_mod = _load_module_from_path(
            "aegis_api_sse_test",
            REPO_ROOT / "apps" / "api" / "sse.py",
        )
        frame = sse_mod.format_sse_event(
            turn_id="turn-123",
            seq=1,
            event="status",
            payload={"step": "routing"},
        )
        self.assertTrue(frame.startswith("id: turn-123:1\nevent: status\ndata: "))
        self.assertTrue(frame.endswith("\n\n"))
        with self.assertRaises(ValueError):
            sse_mod.format_sse_event(turn_id="turn-123", seq=1, event="invalid", payload={})

        mw_mod = _load_module_from_path(
            "aegis_api_middleware_test",
            REPO_ROOT / "apps" / "api" / "middleware.py",
        )
        client_trace = "4bf92f3577b34da6a3ce929d0e0e4736"
        header = f"00-{client_trace}-00f067aa0ba902b7-01"

        untrusted_id, span_id = mw_mod.extract_or_mint_trace_id(header, trust_traceparent=False)
        self.assertEqual(len(untrusted_id), 32)
        self.assertEqual(len(span_id), 16)
        self.assertNotEqual(untrusted_id, client_trace)

        trusted_id, _ = mw_mod.extract_or_mint_trace_id(header, trust_traceparent=True)
        self.assertEqual(trusted_id, client_trace)

    def test_k8s_network_policies_enforce_clamav_and_inference_isolation(self) -> None:
        netpol_text = (
            REPO_ROOT / "infra" / "k8s" / "base" / "network-policies.yaml"
        ).read_text(encoding="utf-8")
        for policy_name in (
            "default-deny-all",
            "quarantine-clamav-netpol",
            "rag-ml-inference-netpol",
            "rag-worker-ingest-netpol",
            "rag-worker-outbox-netpol",
            "rag-api-netpol",
        ):
            self.assertIn(f"name: {policy_name}", netpol_text)

        # Verify rag-ml-inference policy does not allow 0.0.0.0/0 external egress.
        ml_section = netpol_text.split("name: rag-ml-inference-netpol", 1)[1].split("---", 1)[0]
        self.assertNotIn("0.0.0.0/0", ml_section)

        # Verify CGNAT 100.64.0.0/10 is excluded alongside RFC1918/IMDS on public egress rules.
        self.assertIn("100.64.0.0/10", netpol_text)

        # Verify quarantine-clamav policy does not reference postgres, neo4j, redis, or minio.
        clamav_section = netpol_text.split(
            "name: quarantine-clamav-netpol", 1
        )[1].split("---", 1)[0]
        for forbidden_store in ("postgres", "neo4j", "redis-cache", "redis-auth", "minio"):
            self.assertNotIn(forbidden_store, clamav_section)

    def test_web_package_json_nginx_and_dockerfile_security(self) -> None:
        pkg = json.loads((REPO_ROOT / "apps" / "web" / "package.json").read_text(encoding="utf-8"))
        self.assertIn("react", pkg["dependencies"])
        self.assertIn("vite", pkg["devDependencies"])
        self.assertIn("@playwright/test", pkg["devDependencies"])
        self.assertIn("@axe-core/playwright", pkg["devDependencies"])
        self.assertIn("esbuild", pkg.get("pnpm", {}).get("onlyBuiltDependencies", []))
        self.assertTrue((REPO_ROOT / "apps" / "web" / "node-env.d.ts").is_file())
        pnpm_ws = (REPO_ROOT / "apps" / "web" / "pnpm-workspace.yaml").read_text(encoding="utf-8")
        self.assertIn("esbuild: true", pnpm_ws)
        for group in ("dependencies", "devDependencies"):
            for name, spec in pkg[group].items():
                self.assertIn("<", spec, f"npm dependency {name!r} must have an upper bound")

        nginx_conf = (REPO_ROOT / "apps" / "web" / "nginx.conf").read_text(encoding="utf-8")
        block_match = re.search(
            r"location\s+~\*\s+(\S+)\s*\{\s*return\s+404;\s*\}",
            nginx_conf,
        )
        self.assertIsNotNone(
            block_match,
            "nginx.conf must block internal endpoints via a case-insensitive regex returning 404",
        )
        assert block_match is not None
        self.assertEqual(
            block_match.group(1),
            r"^/v1/(metrics|docs|openapi\.json)(/|$)",
        )
        self.assertNotIn("location ^~ /v1/", nginx_conf)

        blocked_re = re.compile(block_match.group(1), re.IGNORECASE)
        for blocked_path in (
            "/v1/metrics",
            "/v1/metrics/",
            "/v1/metrics/prometheus",
            "/v1/METRICS",
            "/v1/docs",
            "/v1/docs/",
            "/v1/docs/oauth2-redirect",
            "/v1/DOCS/oauth2-redirect",
            "/v1/openapi.json",
            "/v1/openapi.json/",
            "/v1/openapi.json/extra",
            "/v1/OpenAPI.JSON",
        ):
            self.assertIsNotNone(
                blocked_re.search(blocked_path),
                f"Expected nginx 404 regex to block {blocked_path!r}",
            )

        for allowed_path in (
            "/v1/documents",
            "/v1/documents/123",
            "/v1/documents/presign",
            "/v1/healthz",
            "/v1/readyz",
            "/v1/auth/login",
            "/v1/chat/sessions",
            "/v1/admin/documents",
            "/v1/openapiXjson",
            "/v1/docs-summary",
            "/v1/metrics-report",
            "/",
            "/docs",
        ):
            self.assertIsNone(
                blocked_re.search(allowed_path),
                f"Expected nginx 404 regex NOT to block {allowed_path!r}",
            )

        web_dockerfile = (REPO_ROOT / "apps" / "web" / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("pnpm-lock.yaml", web_dockerfile)
        self.assertIn("--frozen-lockfile", web_dockerfile)
        self.assertNotIn("--no-frozen-lockfile", web_dockerfile)

    def test_ci_cd_workflow_wires_tier1_tier2_and_ui_e2e(self) -> None:
        ci_text = (REPO_ROOT / ".github" / "workflows" / "ci-cd.yml").read_text(encoding="utf-8")
        for expected in (
            "tier1-unit-and-static",
            "tier2-integration",
            "ui-e2e-and-a11y",
            "ruff check .",
            "mypy --strict",
            "mypy apps/api apps/worker apps/ml-inference packages",
            "openapi-spec-validator openapi.yaml",
            "Dockerfile.api",
            "openapi.yaml",
            "ontology.yaml",
            "prompts/sync.py --dry-run",
            "playwright",
        ):
            self.assertIn(expected, ci_text)


if __name__ == "__main__":
    unittest.main()
