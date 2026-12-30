"""Unit tests for per-service Pydantic BaseSettings (`packages/core/config.py`)."""

from __future__ import annotations

import pytest
from core.config import (
    AdminCliSettings,
    ApiSettings,
    MlInferenceSettings,
    WorkerIngestSettings,
    WorkerOutboxSettings,
    validate_model_pin,
)
from pydantic import ValidationError

VALID_SHA = "a" * 64


def _prod_digests() -> dict[str, str]:
    return {
        "nli_model": f"local:deberta-v3-large-mnli-fever-anli@sha256:{VALID_SHA}",
        "reranker_model": f"local:bge-reranker-v2-m3@sha256:{VALID_SHA}",
        "presidio_spacy_model": f"local:en_core_web_lg-3.8.0@sha256:{VALID_SHA}",
    }


def _prod_api_kwargs(env: str = "production") -> dict[str, object]:
    digests = _prod_digests()
    return {
        "environment": env,
        "kms_provider": "aws",
        "audit_kms_key_id": "arn:aws:kms:us-east-1:123456789012:key/audit-key",
        "jwt_local_private_key_pem": "-----BEGIN PRIVATE KEY-----\ntest\n-----END PRIVATE KEY-----",
        "jwt_local_public_jwks_json": '{"keys":[{"kty":"OKP","kid":"2026-12-primary"}]}',
        "auth_hmac_pepper": "super-secret-prod-pepper-value",
        "auth_cookie_secure": True,
        "nli_model": digests["nli_model"],
        "reranker_model": digests["reranker_model"],
    }


def test_all_five_settings_classes_boot_in_development_and_ignore_extra_os_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.96.0.1")
    monkeypatch.setenv("HOSTNAME", "rag-api-7f8b9c-abcde")
    monkeypatch.setenv("UNRELATED_CONTAINER_VAR", "ignored-safely")

    api = ApiSettings(_env_file=None)
    ingest = WorkerIngestSettings(_env_file=None)
    outbox = WorkerOutboxSettings(_env_file=None)
    ml = MlInferenceSettings(_env_file=None)
    cli = AdminCliSettings(_env_file=None)

    assert api.environment == "development"
    assert api.ontology_version == "2026-01"
    assert api.sandbox_microvm_provider == "disabled"
    assert ingest.queue_heavy_concurrency == 2
    assert outbox.queue_fast_concurrency == 4
    assert ml.ml_inference_port == 8001
    assert cli.bootstrap_invite_ttl_seconds == 86400


def test_role_scoped_database_and_redis_urls_are_strictly_separated() -> None:
    api = ApiSettings(_env_file=None)
    ingest = WorkerIngestSettings(_env_file=None)
    outbox = WorkerOutboxSettings(_env_file=None)
    ml = MlInferenceSettings(_env_file=None)
    cli = AdminCliSettings(_env_file=None)

    # Role-scoped DB URLs
    assert hasattr(api, "database_url")
    assert not hasattr(api, "database_outbox_url")
    assert not hasattr(api, "database_admin_url")

    assert hasattr(ingest, "database_url")
    assert not hasattr(ingest, "database_outbox_url")
    assert not hasattr(ingest, "database_admin_url")
    assert not hasattr(ingest, "redis_auth_url")

    assert hasattr(outbox, "database_outbox_url")
    assert not hasattr(outbox, "database_url")
    assert not hasattr(outbox, "database_admin_url")

    assert not hasattr(ml, "database_url")
    assert not hasattr(ml, "redis_url")
    assert not hasattr(ml, "redis_auth_url")
    assert not hasattr(ml, "s3_endpoint")

    assert hasattr(cli, "database_admin_url")
    assert hasattr(cli, "redis_auth_url")
    assert not hasattr(cli, "database_url")
    assert not hasattr(cli, "database_outbox_url")


@pytest.mark.parametrize(
    ("cache_url", "auth_url"),
    [
        ("redis://localhost:6379/0", "redis://localhost:6379/0"),
        ("redis://localhost:6379/0", "redis://localhost:6379/1"),
        ("redis://REDIS-HOST/0", "rediss://redis-host:6379/2"),
    ],
)
def test_split_redis_rejects_same_instance_cache_and_auth_urls(
    cache_url: str, auth_url: str
) -> None:
    with pytest.raises(ValidationError, match="REDIS_AUTH_URL"):
        ApiSettings(_env_file=None, redis_url=cache_url, redis_auth_url=auth_url)

    with pytest.raises(ValidationError, match="REDIS_AUTH_URL"):
        WorkerOutboxSettings(_env_file=None, redis_url=cache_url, redis_auth_url=auth_url)


@pytest.mark.parametrize("env", ["staging", "production"])
def test_auth_cookie_secure_required_in_staging_and_production(env: str) -> None:
    kwargs = _prod_api_kwargs(env)
    kwargs["auth_cookie_secure"] = False
    with pytest.raises(ValidationError, match="AUTH_COOKIE_SECURE"):
        ApiSettings(_env_file=None, **kwargs)

    valid = ApiSettings(_env_file=None, **_prod_api_kwargs(env))
    assert valid.auth_cookie_secure is True


@pytest.mark.parametrize("env", ["staging", "production"])
def test_dev_seed_admin_forbidden_outside_development(env: str) -> None:
    kwargs = _prod_api_kwargs(env)
    kwargs["dev_seed_admin_enabled"] = True
    with pytest.raises(ValidationError, match="DEV_SEED_ADMIN_ENABLED"):
        ApiSettings(_env_file=None, **kwargs)

    with pytest.raises(ValidationError, match="DEV_SEED_ADMIN_ENABLED"):
        AdminCliSettings(
            _env_file=None,
            environment=env,
            kms_provider="aws",
            audit_kms_key_id="arn:aws:kms:us-east-1:123456789012:key/audit-key",
            dev_seed_admin_enabled=True,
        )


def test_dev_seed_admin_allowed_in_development() -> None:
    api = ApiSettings(_env_file=None, environment="development", dev_seed_admin_enabled=True)
    assert api.dev_seed_admin_enabled is True


@pytest.mark.parametrize("provider", ["e2b", "gvisor", "in-process", "docker"])
def test_sandbox_microvm_provider_must_be_disabled_in_v1(provider: str) -> None:
    with pytest.raises(ValidationError, match="SANDBOX_MICROVM_PROVIDER"):
        ApiSettings(_env_file=None, sandbox_microvm_provider=provider)


@pytest.mark.parametrize(
    "bad_pin",
    [
        "",
        "   ",
        "gpt-4o",
        "openai:gpt-4o",
        "gpt-4o-mini",
        "openai:gpt-4o-mini",
        "claude-sonnet-latest",
        "anthropic:claude-sonnet-latest",
        "gemini-flash",
        "vertex:gemini-flash",
        "gemini-2.5-flash",
        "vertex:gemini-2.5-flash",
        "openai:custom-model-latest",
        "openai:text-embedding-3-large",
        "local:bge-reranker-v2-m3",
        "local:deberta-v3-large-mnli@sha256:not-a-valid-hex-digest",
    ],
)
def test_floating_and_unpinned_model_aliases_rejected(bad_pin: str) -> None:
    with pytest.raises(ValueError):
        validate_model_pin(bad_pin, role="LLM_MODEL_FAST", environment="development")


def test_placeholder_digest_rejected_in_staging_and_production() -> None:
    with pytest.raises(ValidationError, match="REPLACE_WITH_DIGEST"):
        MlInferenceSettings(_env_file=None, environment="production")

    digests = _prod_digests()
    ok = MlInferenceSettings(
        _env_file=None,
        environment="production",
        nli_model=digests["nli_model"],
        reranker_model=digests["reranker_model"],
        presidio_spacy_model=digests["presidio_spacy_model"],
    )
    assert ok.environment == "production"


def test_kms_provider_and_webhook_email_guards() -> None:
    with pytest.raises(ValidationError, match="KMS_KEY_POLICY"):
        ApiSettings(_env_file=None, kms_key_policy="shared")

    with pytest.raises(ValidationError, match="EMAIL_WEBHOOK_URL"):
        ApiSettings(_env_file=None, email_provider="webhook")

    with pytest.raises(ValidationError, match="EMAIL_WEBHOOK_SECRET"):
        ApiSettings(
            _env_file=None,
            email_provider="webhook",
            email_webhook_url="https://hooks.example.test/email",
        )

    with pytest.raises(ValidationError, match="http:// or https://"):
        ApiSettings(
            _env_file=None,
            email_provider="webhook",
            email_webhook_url="ftp://hooks.example.test/email",
            email_webhook_secret="secret-token",
        )

    with pytest.raises(ValidationError, match="KMS_PROVIDER"):
        WorkerIngestSettings(_env_file=None, environment="production", kms_provider="local")


@pytest.mark.parametrize(
    ("override", "expected_match"),
    [
        ({"jwt_local_private_key_pem": ""}, "JWT_LOCAL_PRIVATE_KEY_PEM"),
        ({"jwt_local_public_jwks_json": ""}, "JWT_LOCAL_PUBLIC_JWKS_JSON"),
        ({"auth_hmac_pepper": "change-me"}, "AUTH_HMAC_PEPPER"),
        ({"audit_kms_key_id": ""}, "AUDIT_KMS_KEY_ID"),
        ({"email_provider": "smtp", "smtp_use_tls": False}, "SMTP_USE_TLS"),
        (
            {
                "email_provider": "webhook",
                "email_webhook_url": "http://hooks.internal/mail",
                "email_webhook_secret": "real-secret",
            },
            "https://",
        ),
        ({"cors_allowed_origins": "*"}, "CORS_ALLOWED_ORIGINS"),
        ({"oidc_allowed_redirect_origins": "https://app.example.test, *"}, "OIDC_ALLOWED_REDIRECT"),
        (
            {"database_url": "postgresql+asyncpg://postgres:secret@db:5432/aegis"},
            "DATABASE_URL",
        ),
        (
            {"database_url": "postgresql+asyncpg://aegis_admin:secret@db:5432/aegis"},
            "DATABASE_URL",
        ),
    ],
)
def test_staging_and_production_fail_closed_security_guards(
    override: dict[str, object], expected_match: str
) -> None:
    kwargs = _prod_api_kwargs("production")
    kwargs.update(override)
    with pytest.raises(ValidationError, match=expected_match):
        ApiSettings(_env_file=None, **kwargs)


def test_worker_cli_url_role_embedding_and_origin_validation() -> None:
    with pytest.raises(ValidationError, match="DATABASE_URL"):
        WorkerIngestSettings(_env_file=None, database_url="mysql://aegis_app@localhost/aegis")

    with pytest.raises(ValidationError, match="DATABASE_OUTBOX_URL"):
        WorkerOutboxSettings(
            _env_file=None,
            database_outbox_url="postgresql+asyncpg://aegis_app:pass@localhost:5432/aegis",
        )

    with pytest.raises(ValidationError, match="DATABASE_ADMIN_URL"):
        AdminCliSettings(
            _env_file=None,
            database_admin_url="postgresql+asyncpg://aegis_app:pass@localhost:5432/aegis",
        )

    with pytest.raises(ValidationError, match="REDIS_AUTH_URL"):
        AdminCliSettings(_env_file=None, redis_auth_url="http://localhost:6380/0")

    with pytest.raises(ValidationError, match="EMBEDDING_PROVIDER"):
        ApiSettings(_env_file=None, embedding_provider="unsupported-vendor")

    api = ApiSettings(
        _env_file=None,
        cors_allowed_origins="https://a.example.test, https://b.example.test , ",
        oidc_allowed_redirect_origins="https://a.example.test,https://c.example.test",
    )
    assert api.cors_allowed_origins_list == ["https://a.example.test", "https://b.example.test"]
    assert api.oidc_allowed_redirect_origins_list == [
        "https://a.example.test",
        "https://c.example.test",
    ]


@pytest.mark.parametrize(
    ("bad_pin", "env"),
    [
        ("openai:gpt-4o-mini 2024-07-18", "development"),
        (":gpt-4o-mini-2024-07-18", "development"),
        ("openai:", "development"),
        ("local:bge-reranker-v2-m3@sha256:REPLACE_WITH_DIGEST", "staging"),
        ("openai:custom-model@sha256:REPLACE_WITH_DIGEST", "staging"),
    ],
)
def test_validate_model_pin_edge_cases(bad_pin: str, env: str) -> None:
    with pytest.raises(ValueError):
        validate_model_pin(bad_pin, role="LLM_MODEL_FAST", environment=env)  # type: ignore[arg-type]
