"""Unit tests for per-service Pydantic BaseSettings (`packages/core/config.py`)."""

from __future__ import annotations

import pytest
from core.config import (
    AdminCliSettings,
    ApiSettings,
    Environment,
    MlInferenceSettings,
    WorkerIngestSettings,
    WorkerOutboxSettings,
    validate_model_pin,
)
from pydantic import ValidationError

VALID_SHA = "a" * 64
SYNTHETIC_TEST_PEM = (
    "-----BEGIN PRIVATE KEY-----\n"
    "SYNTHETIC_TEST_ONLY_ED25519_KEY_MATERIAL_NOT_A_REAL_SECRET\n"
    "-----END PRIVATE KEY-----"
)
SYNTHETIC_TEST_JWKS = (
    '{"keys":[{"kty":"OKP","crv":"Ed25519","use":"sig",'
    '"kid":"2026-12-primary","x":"SYNTHETIC_TEST_PUBLIC_KEY_MATERIAL"}]}'
)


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
        "database_url": "postgresql+asyncpg://aegis_app:prod-db-secret-key@db:5432/aegis",
        "neo4j_password": "prod-neo4j-secret-value",
        "s3_access_key": "AKIAEXAMPLEPRODKEY",
        "s3_secret_key": "prod-s3-secret-key-value",
        "llm_api_key": "sk-prod-llm-secret-value",
        "kms_provider": "aws",
        "audit_kms_key_id": "arn:aws:kms:us-east-1:123456789012:key/audit-key",
        "jwt_local_private_key_pem": SYNTHETIC_TEST_PEM,
        "jwt_local_public_jwks_json": SYNTHETIC_TEST_JWKS,
        "auth_hmac_pepper": "super-secret-prod-pepper-value",
        "auth_cookie_secure": True,
        "cors_allowed_origins": "https://app.aegisgraph.example",
        "oidc_allowed_redirect_origins": "https://app.aegisgraph.example",
        "nli_model": digests["nli_model"],
        "reranker_model": digests["reranker_model"],
    }


def _prod_ingest_kwargs(env: str = "production") -> dict[str, object]:
    return {
        "environment": env,
        "database_url": "postgresql+asyncpg://aegis_app:prod-db-secret-key@db:5432/aegis",
        "s3_access_key": "AKIAEXAMPLEPRODKEY",
        "s3_secret_key": "prod-s3-secret-key-value",
        "llm_api_key": "sk-prod-llm-secret-value",
        "kms_provider": "aws",
    }


def _prod_outbox_kwargs(env: str = "production") -> dict[str, object]:
    return {
        "environment": env,
        "database_outbox_url": (
            "postgresql+asyncpg://aegis_outbox_relay:prod-outbox-secret@db:5432/aegis"
        ),
        "neo4j_password": "prod-neo4j-secret-value",
        "s3_access_key": "AKIAEXAMPLEPRODKEY",
        "s3_secret_key": "prod-s3-secret-key-value",
        "llm_api_key": "sk-prod-llm-secret-value",
        "kms_provider": "aws",
        "audit_kms_key_id": "arn:aws:kms:us-east-1:123456789012:key/audit-key",
    }


def _prod_admin_cli_kwargs(env: str = "production") -> dict[str, object]:
    return {
        "environment": env,
        "database_admin_url": "postgresql+asyncpg://aegis_admin:prod-admin-secret@db:5432/aegis",
        "neo4j_password": "prod-neo4j-secret-value",
        "s3_access_key": "AKIAEXAMPLEPRODKEY",
        "s3_secret_key": "prod-s3-secret-key-value",
        "kms_provider": "aws",
        "audit_kms_key_id": "arn:aws:kms:us-east-1:123456789012:key/audit-key",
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

    # Role-scoped DB URLs and WORM audit key separation
    assert hasattr(api, "database_url")
    assert hasattr(api, "audit_kms_key_id")
    assert not hasattr(api, "database_outbox_url")
    assert not hasattr(api, "database_admin_url")

    assert hasattr(ingest, "database_url")
    assert not hasattr(ingest, "database_outbox_url")
    assert not hasattr(ingest, "database_admin_url")
    assert not hasattr(ingest, "redis_auth_url")
    assert not hasattr(ingest, "audit_kms_key_id")

    assert hasattr(outbox, "database_outbox_url")
    assert hasattr(outbox, "audit_kms_key_id")
    assert not hasattr(outbox, "database_url")
    assert not hasattr(outbox, "database_admin_url")

    assert not hasattr(ml, "database_url")
    assert not hasattr(ml, "redis_url")
    assert not hasattr(ml, "redis_auth_url")
    assert not hasattr(ml, "s3_endpoint")

    assert hasattr(cli, "database_admin_url")
    assert hasattr(cli, "redis_auth_url")
    assert hasattr(cli, "audit_kms_key_id")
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

    cli_kwargs = _prod_admin_cli_kwargs(env)
    cli_kwargs["dev_seed_admin_enabled"] = True
    with pytest.raises(ValidationError, match="DEV_SEED_ADMIN_ENABLED"):
        AdminCliSettings(_env_file=None, **cli_kwargs)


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

    ingest_kwargs = _prod_ingest_kwargs("production")
    ingest_kwargs["kms_provider"] = "local"
    with pytest.raises(ValidationError, match="KMS_PROVIDER"):
        WorkerIngestSettings(_env_file=None, **ingest_kwargs)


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
def test_validate_model_pin_edge_cases(bad_pin: str, env: Environment) -> None:
    with pytest.raises(ValueError):
        validate_model_pin(bad_pin, role="LLM_MODEL_FAST", environment=env)


@pytest.mark.parametrize(
    "encoded_role",
    [
        "aegis%5Fadmin",
        "AEGIS%5fADMIN",
        "%61egis%5Fadmin",
        "aegis%5Fmigrator",
        "aegis%5Foutbox%5Frelay",
        "%20aegis%5Fadmin%20",
    ],
)
def test_postgres_role_rejects_url_encoded_bypass_on_api_and_ingest(encoded_role: str) -> None:
    url = f"postgresql+asyncpg://{encoded_role}:real-secret@db:5432/aegis"
    with pytest.raises(ValidationError, match="DATABASE_URL"):
        ApiSettings(_env_file=None, database_url=url)
    with pytest.raises(ValidationError, match="DATABASE_URL"):
        WorkerIngestSettings(_env_file=None, database_url=url)


@pytest.mark.parametrize("env", ["staging", "production"])
def test_postgres_role_rejects_url_encoded_superuser_and_mismatched_roles(env: str) -> None:
    api_kwargs = _prod_api_kwargs(env)
    api_kwargs["database_url"] = "postgresql+asyncpg://%70ostgres:real-secret@db:5432/aegis"
    with pytest.raises(ValidationError, match="DATABASE_URL"):
        ApiSettings(_env_file=None, **api_kwargs)

    outbox_kwargs = _prod_outbox_kwargs(env)
    outbox_kwargs["database_outbox_url"] = (
        "postgresql+asyncpg://aegis%5Fapp:real-secret@db:5432/aegis"
    )
    with pytest.raises(ValidationError, match="DATABASE_OUTBOX_URL"):
        WorkerOutboxSettings(_env_file=None, **outbox_kwargs)

    cli_kwargs = _prod_admin_cli_kwargs(env)
    cli_kwargs["database_admin_url"] = (
        "postgresql+asyncpg://aegis%5Foutbox%5Frelay:real-secret@db:5432/aegis"
    )
    with pytest.raises(ValidationError, match="DATABASE_ADMIN_URL"):
        AdminCliSettings(_env_file=None, **cli_kwargs)


@pytest.mark.parametrize("env", ["staging", "production"])
@pytest.mark.parametrize(
    ("field_name", "bad_value", "expected_match"),
    [
        ("llm_api_key", "change-me", "LLM_API_KEY"),
        ("llm_api_key", "  CHANGE-ME  ", "LLM_API_KEY"),
        ("llm_api_key", "minioadmin", "LLM_API_KEY"),
        ("llm_api_key", "", "LLM_API_KEY"),
        ("embedding_api_key", "change-me", "EMBEDDING_API_KEY"),
        ("embedding_api_key", "minioadmin", "EMBEDDING_API_KEY"),
        ("neo4j_password", "change-me", "NEO4J_PASSWORD"),
        ("neo4j_password", "MINIOADMIN", "NEO4J_PASSWORD"),
        ("neo4j_password", "   ", "NEO4J_PASSWORD"),
        ("s3_access_key", "minioadmin", "S3_ACCESS_KEY"),
        ("s3_access_key", "  MinioAdmin  ", "S3_ACCESS_KEY"),
        ("s3_access_key", "change-me", "S3_ACCESS_KEY"),
        ("s3_access_key", "", "S3_ACCESS_KEY"),
        ("s3_secret_key", "minioadmin", "S3_SECRET_KEY"),
        ("s3_secret_key", "CHANGE-ME", "S3_SECRET_KEY"),
        ("s3_secret_key", "", "S3_SECRET_KEY"),
        ("audit_kms_key_id", "change-me", "AUDIT_KMS_KEY_ID"),
        (
            "database_url",
            "postgresql+asyncpg://aegis_app:change-me@db:5432/aegis",
            "DATABASE_URL",
        ),
        (
            "database_url",
            "postgresql+asyncpg://aegis_app:CHANGE-ME@db:5432/aegis",
            "DATABASE_URL",
        ),
        (
            "database_url",
            "postgresql+asyncpg://aegis_app:change%2Dme@db:5432/aegis",
            "DATABASE_URL",
        ),
        (
            "database_url",
            "postgresql+asyncpg://aegis_app:%20change-me%20@db:5432/aegis",
            "DATABASE_URL",
        ),
        (
            "database_url",
            "postgresql+asyncpg://aegis_app:minioadmin@db:5432/aegis",
            "DATABASE_URL",
        ),
        (
            "database_url",
            "postgresql+asyncpg://aegis_app:@db:5432/aegis",
            "DATABASE_URL",
        ),
        (
            "database_url",
            "postgresql+asyncpg://aegis_app@db:5432/aegis",
            "DATABASE_URL",
        ),
    ],
)
def test_api_rejects_placeholder_credentials_in_staging_and_production(
    env: str, field_name: str, bad_value: str, expected_match: str
) -> None:
    kwargs = _prod_api_kwargs(env)
    kwargs[field_name] = bad_value
    with pytest.raises(ValidationError, match=expected_match):
        ApiSettings(_env_file=None, **kwargs)


@pytest.mark.parametrize("env", ["staging", "production"])
def test_worker_ingest_succeeds_without_audit_kms_key_and_rejects_placeholders(
    env: str,
) -> None:
    # WorkerIngestSettings does not export WORM audit logs, so AUDIT_KMS_KEY_ID is not required.
    valid = WorkerIngestSettings(_env_file=None, **_prod_ingest_kwargs(env))
    assert valid.environment == env
    assert not hasattr(valid, "audit_kms_key_id")

    # Even if AUDIT_KMS_KEY_ID is set in the environment, extra="ignore" handles it cleanly.
    also_valid = WorkerIngestSettings(
        _env_file=None, **_prod_ingest_kwargs(env), audit_kms_key_id=""
    )
    assert also_valid.environment == env

    for field_name, bad_value, match in (
        ("llm_api_key", "change-me", "LLM_API_KEY"),
        ("s3_access_key", "minioadmin", "S3_ACCESS_KEY"),
        ("s3_secret_key", "minioadmin", "S3_SECRET_KEY"),
        (
            "database_url",
            "postgresql+asyncpg://aegis_app:change%2Dme@db:5432/aegis",
            "DATABASE_URL",
        ),
    ):
        kwargs = _prod_ingest_kwargs(env)
        kwargs[field_name] = bad_value
        with pytest.raises(ValidationError, match=match):
            WorkerIngestSettings(_env_file=None, **kwargs)


@pytest.mark.parametrize("env", ["staging", "production"])
def test_worker_outbox_and_admin_cli_reject_placeholders_and_require_audit_kms_key(
    env: str,
) -> None:
    valid_outbox = WorkerOutboxSettings(_env_file=None, **_prod_outbox_kwargs(env))
    assert valid_outbox.environment == env

    for field_name, bad_value, match in (
        ("llm_api_key", "change-me", "LLM_API_KEY"),
        ("neo4j_password", "change-me", "NEO4J_PASSWORD"),
        ("s3_access_key", "minioadmin", "S3_ACCESS_KEY"),
        ("s3_secret_key", "minioadmin", "S3_SECRET_KEY"),
        ("audit_kms_key_id", "", "AUDIT_KMS_KEY_ID"),
        (
            "database_outbox_url",
            "postgresql+asyncpg://aegis_outbox_relay:change%2Dme@db:5432/aegis",
            "DATABASE_OUTBOX_URL",
        ),
    ):
        kwargs = _prod_outbox_kwargs(env)
        kwargs[field_name] = bad_value
        with pytest.raises(ValidationError, match=match):
            WorkerOutboxSettings(_env_file=None, **kwargs)

    valid_cli = AdminCliSettings(_env_file=None, **_prod_admin_cli_kwargs(env))
    assert valid_cli.environment == env

    for field_name, bad_value, match in (
        ("neo4j_password", "change-me", "NEO4J_PASSWORD"),
        ("s3_access_key", "minioadmin", "S3_ACCESS_KEY"),
        ("s3_secret_key", "minioadmin", "S3_SECRET_KEY"),
        ("audit_kms_key_id", "", "AUDIT_KMS_KEY_ID"),
        (
            "database_admin_url",
            "postgresql+asyncpg://aegis_admin:change%2Dme@db:5432/aegis",
            "DATABASE_ADMIN_URL",
        ),
    ):
        kwargs = _prod_admin_cli_kwargs(env)
        kwargs[field_name] = bad_value
        with pytest.raises(ValidationError, match=match):
            AdminCliSettings(_env_file=None, **kwargs)


def test_development_allows_default_placeholder_credentials() -> None:
    api = ApiSettings(_env_file=None, environment="development")
    ingest = WorkerIngestSettings(_env_file=None, environment="development")
    outbox = WorkerOutboxSettings(_env_file=None, environment="development")
    cli = AdminCliSettings(_env_file=None, environment="development")

    assert api.llm_api_key.get_secret_value() == "change-me"
    assert api.neo4j_password.get_secret_value() == "change-me"
    assert api.s3_access_key == "minioadmin"
    assert ingest.s3_secret_key.get_secret_value() == "minioadmin"
    assert outbox.neo4j_password.get_secret_value() == "change-me"
    assert cli.neo4j_password.get_secret_value() == "change-me"


@pytest.mark.parametrize("env", ["staging", "production"])
@pytest.mark.parametrize("bad_secret", ["change-me", "  CHANGE-ME  ", "minioadmin", "MINIOADMIN"])
def test_email_webhook_and_smtp_reject_placeholder_secrets_in_staging_and_production(
    env: str, bad_secret: str
) -> None:
    for settings_cls, builder in (
        (ApiSettings, _prod_api_kwargs),
        (WorkerOutboxSettings, _prod_outbox_kwargs),
        (AdminCliSettings, _prod_admin_cli_kwargs),
    ):
        webhook_kwargs = builder(env)
        webhook_kwargs.update(
            {
                "email_provider": "webhook",
                "email_webhook_url": "https://hooks.example.test/email",
                "email_webhook_secret": bad_secret,
            }
        )
        with pytest.raises(ValidationError, match="EMAIL_WEBHOOK_SECRET"):
            settings_cls(_env_file=None, **webhook_kwargs)

        smtp_kwargs = builder(env)
        smtp_kwargs.update(
            {
                "email_provider": "smtp",
                "smtp_use_tls": True,
                "smtp_user": "mailer@aegisgraph.internal",
                "smtp_password": bad_secret,
            }
        )
        with pytest.raises(ValidationError, match="SMTP_PASSWORD"):
            settings_cls(_env_file=None, **smtp_kwargs)


@pytest.mark.parametrize("env", ["staging", "production"])
def test_email_smtp_empty_password_rejected_when_user_set_and_valid_creds_accepted(
    env: str,
) -> None:
    # Empty SMTP password fails when smtp_user is configured.
    api_bad = _prod_api_kwargs(env)
    api_bad.update(
        {
            "email_provider": "smtp",
            "smtp_use_tls": True,
            "smtp_user": "mailer@aegisgraph.internal",
            "smtp_password": "",
        }
    )
    with pytest.raises(ValidationError, match="SMTP_PASSWORD"):
        ApiSettings(_env_file=None, **api_bad)

    # Placeholder SMTP password fails even if smtp_user is unset.
    api_bad_no_user = _prod_api_kwargs(env)
    api_bad_no_user.update(
        {
            "email_provider": "smtp",
            "smtp_use_tls": True,
            "smtp_user": "",
            "smtp_password": "change-me",
        }
    )
    with pytest.raises(ValidationError, match="SMTP_PASSWORD"):
        ApiSettings(_env_file=None, **api_bad_no_user)

    # Valid non-placeholder webhook and SMTP credentials succeed.
    api_webhook = _prod_api_kwargs(env)
    api_webhook.update(
        {
            "email_provider": "webhook",
            "email_webhook_url": "https://hooks.example.test/email",
            "email_webhook_secret": "real-hmac-webhook-secret",
        }
    )
    assert ApiSettings(_env_file=None, **api_webhook).email_provider == "webhook"

    api_smtp_auth = _prod_api_kwargs(env)
    api_smtp_auth.update(
        {
            "email_provider": "smtp",
            "smtp_use_tls": True,
            "smtp_user": "mailer@aegisgraph.internal",
            "smtp_password": "real-smtp-password",
        }
    )
    assert ApiSettings(_env_file=None, **api_smtp_auth).email_provider == "smtp"

    # Unauthenticated internal TLS SMTP relay (empty user & empty password) succeeds.
    api_smtp_relay = _prod_api_kwargs(env)
    api_smtp_relay.update(
        {
            "email_provider": "smtp",
            "smtp_use_tls": True,
            "smtp_user": "",
            "smtp_password": "",
        }
    )
    assert ApiSettings(_env_file=None, **api_smtp_relay).email_provider == "smtp"


def test_email_placeholder_secrets_allowed_in_development() -> None:
    dev_webhook = ApiSettings(
        _env_file=None,
        environment="development",
        email_provider="webhook",
        email_webhook_url="http://localhost:9999/email",
        email_webhook_secret="change-me",
    )
    assert dev_webhook.email_provider == "webhook"

    dev_smtp = ApiSettings(
        _env_file=None,
        environment="development",
        email_provider="smtp",
        smtp_use_tls=False,
        smtp_user="dev-mailer",
        smtp_password="change-me",
    )
    assert dev_smtp.email_provider == "smtp"


@pytest.mark.parametrize("bad_url", ["", "   ", "http://localhost:6379/1", "amqp://guest@broker/"])
def test_worker_celery_broker_and_result_backend_require_redis_scheme(bad_url: str) -> None:
    with pytest.raises(ValidationError, match="CELERY_BROKER_URL"):
        WorkerIngestSettings(_env_file=None, celery_broker_url=bad_url)
    with pytest.raises(ValidationError, match="CELERY_RESULT_BACKEND"):
        WorkerIngestSettings(_env_file=None, celery_result_backend=bad_url)
    with pytest.raises(ValidationError, match="CELERY_BROKER_URL"):
        WorkerOutboxSettings(_env_file=None, celery_broker_url=bad_url)
    with pytest.raises(ValidationError, match="CELERY_RESULT_BACKEND"):
        WorkerOutboxSettings(_env_file=None, celery_result_backend=bad_url)


@pytest.mark.parametrize(
    ("auth_url", "colliding_celery_url"),
    [
        ("redis://localhost:6380/0", "redis://localhost:6380/0"),
        ("redis://localhost:6380/0", "redis://localhost:6380/1"),
        ("redis://redis-auth:6379/0", "rediss://REDIS-AUTH/2"),
    ],
)
def test_worker_outbox_rejects_celery_urls_sharing_auth_redis_instance(
    auth_url: str, colliding_celery_url: str
) -> None:
    with pytest.raises(ValidationError, match="CELERY_BROKER_URL"):
        WorkerOutboxSettings(
            _env_file=None,
            redis_url="redis://redis-cache:6379/0",
            redis_auth_url=auth_url,
            celery_broker_url=colliding_celery_url,
            celery_result_backend="redis://redis-cache:6379/2",
        )

    with pytest.raises(ValidationError, match="CELERY_RESULT_BACKEND"):
        WorkerOutboxSettings(
            _env_file=None,
            redis_url="redis://redis-cache:6379/0",
            redis_auth_url=auth_url,
            celery_broker_url="redis://redis-cache:6379/1",
            celery_result_backend=colliding_celery_url,
        )


@pytest.mark.parametrize("env", ["development", "staging", "production"])
@pytest.mark.parametrize(
    "empty_user_url",
    [
        "postgresql+asyncpg://db:5432/aegis",
        "postgresql+asyncpg://:prod-secret@db:5432/aegis",
        "postgresql+asyncpg://%20%20:prod-secret@db:5432/aegis",
    ],
)
def test_postgres_role_rejects_empty_username_across_all_environments(
    env: str, empty_user_url: str
) -> None:
    for settings_cls, builder, field_name, expected_match in (
        (ApiSettings, _prod_api_kwargs, "database_url", "DATABASE_URL"),
        (WorkerIngestSettings, _prod_ingest_kwargs, "database_url", "DATABASE_URL"),
        (WorkerOutboxSettings, _prod_outbox_kwargs, "database_outbox_url", "DATABASE_OUTBOX_URL"),
        (AdminCliSettings, _prod_admin_cli_kwargs, "database_admin_url", "DATABASE_ADMIN_URL"),
    ):
        kwargs = (
            {"environment": "development", field_name: empty_user_url}
            if env == "development"
            else {**builder(env), field_name: empty_user_url}
        )
        with pytest.raises(ValidationError, match=expected_match):
            settings_cls(_env_file=None, **kwargs)


@pytest.mark.parametrize("env", ["development", "staging", "production"])
@pytest.mark.parametrize("migrator_role", ["aegis_migrator", "aegis%5Fmigrator", "AEGIS_MIGRATOR"])
def test_admin_cli_rejects_aegis_migrator_role_across_all_environments(
    env: str, migrator_role: str
) -> None:
    url = f"postgresql+asyncpg://{migrator_role}:prod-admin-secret@db:5432/aegis"
    kwargs = (
        {"environment": "development", "database_admin_url": url}
        if env == "development"
        else {**_prod_admin_cli_kwargs(env), "database_admin_url": url}
    )
    with pytest.raises(ValidationError, match="DATABASE_ADMIN_URL"):
        AdminCliSettings(_env_file=None, **kwargs)


@pytest.mark.parametrize("env", ["development", "staging", "production"])
@pytest.mark.parametrize("superuser", ["postgres", "rdsadmin", "cloudsqlsuperuser", "root"])
def test_postgres_role_rejects_superusers_across_all_services_and_environments(
    env: str, superuser: str
) -> None:
    url = f"postgresql+asyncpg://{superuser}:prod-secret@db:5432/aegis"
    for settings_cls, builder, field_name, expected_match in (
        (ApiSettings, _prod_api_kwargs, "database_url", "DATABASE_URL"),
        (WorkerIngestSettings, _prod_ingest_kwargs, "database_url", "DATABASE_URL"),
        (WorkerOutboxSettings, _prod_outbox_kwargs, "database_outbox_url", "DATABASE_OUTBOX_URL"),
        (AdminCliSettings, _prod_admin_cli_kwargs, "database_admin_url", "DATABASE_ADMIN_URL"),
    ):
        kwargs = (
            {"environment": "development", field_name: url}
            if env == "development"
            else {**builder(env), field_name: url}
        )
        with pytest.raises(ValidationError, match=expected_match):
            settings_cls(_env_file=None, **kwargs)


@pytest.mark.parametrize("env", ["staging", "production"])
@pytest.mark.parametrize("bad_role", ["custom_dba", "azure_pg_admin", "aegis_readonly"])
def test_postgres_role_enforces_explicit_allowlist_in_staging_and_production(
    env: str, bad_role: str
) -> None:
    url = f"postgresql+asyncpg://{bad_role}:prod-secret@db:5432/aegis"
    for settings_cls, builder, field_name, expected_match in (
        (ApiSettings, _prod_api_kwargs, "database_url", "DATABASE_URL"),
        (WorkerIngestSettings, _prod_ingest_kwargs, "database_url", "DATABASE_URL"),
        (WorkerOutboxSettings, _prod_outbox_kwargs, "database_outbox_url", "DATABASE_OUTBOX_URL"),
        (AdminCliSettings, _prod_admin_cli_kwargs, "database_admin_url", "DATABASE_ADMIN_URL"),
    ):
        kwargs = {**builder(env), field_name: url}
        with pytest.raises(ValidationError, match=expected_match):
            settings_cls(_env_file=None, **kwargs)


def test_development_allows_custom_non_privileged_postgres_role() -> None:
    api = ApiSettings(
        _env_file=None,
        environment="development",
        database_url="postgresql+asyncpg://local_dev_user:dev-pass@localhost:5432/aegis",
    )
    assert "local_dev_user" in api.database_url


@pytest.mark.parametrize("env", ["staging", "production"])
@pytest.mark.parametrize(
    "bad_pem",
    [
        "",
        "   ",
        "change-me",
        "MINIOADMIN",
        "not-a-pem-key",
        "-----BEGIN PUBLIC KEY-----\nSYNTHETIC_BODY\n-----END PUBLIC KEY-----",
        "-----BEGIN PRIVATE KEY-----\n-----END PRIVATE KEY-----",
        "-----BEGIN PRIVATE KEY-----\n   \n-----END PRIVATE KEY-----",
        "-----BEGIN PRIVATE KEY-----\nSYNTHETIC_BODY\n-----END RSA PRIVATE KEY-----",
        "-----BEGIN PRIVATE KEY-----SYNTHETIC_BODY-----END PRIVATE KEY-----",
    ],
)
def test_api_rejects_invalid_or_placeholder_jwt_pem_in_staging_and_production(
    env: str, bad_pem: str
) -> None:
    kwargs = _prod_api_kwargs(env)
    kwargs["jwt_local_private_key_pem"] = bad_pem
    with pytest.raises(ValidationError, match="JWT_LOCAL_PRIVATE_KEY_PEM"):
        ApiSettings(_env_file=None, **kwargs)


@pytest.mark.parametrize("env", ["staging", "production"])
def test_api_accepts_valid_rsa_pem_in_staging_and_production(env: str) -> None:
    kwargs = _prod_api_kwargs(env)
    kwargs["jwt_local_algorithm"] = "RS256"
    kwargs["jwt_local_private_key_pem"] = (
        "-----BEGIN RSA PRIVATE KEY-----\n"
        "SYNTHETIC_TEST_ONLY_RSA_KEY_MATERIAL_NOT_A_REAL_SECRET\n"
        "-----END RSA PRIVATE KEY-----"
    )
    settings = ApiSettings(_env_file=None, **kwargs)
    assert settings.jwt_local_algorithm == "RS256"


@pytest.mark.parametrize("env", ["staging", "production"])
@pytest.mark.parametrize(
    "bad_jwks",
    [
        "",
        "   ",
        "change-me",
        "minioadmin",
        "{not-valid-json",
        "[]",
        "{}",
        '{"keys": []}',
        '{"keys": "not-a-list"}',
        '{"keys": ["not-a-dict"]}',
        '{"keys": [{"kty": "OKP"}, 123]}',
    ],
)
def test_api_rejects_invalid_or_placeholder_jwt_jwks_in_staging_and_production(
    env: str, bad_jwks: str
) -> None:
    kwargs = _prod_api_kwargs(env)
    kwargs["jwt_local_public_jwks_json"] = bad_jwks
    with pytest.raises(ValidationError, match="JWT_LOCAL_PUBLIC_JWKS_JSON"):
        ApiSettings(_env_file=None, **kwargs)


@pytest.mark.parametrize("env", ["staging", "production"])
@pytest.mark.parametrize(
    ("field_name", "expected_match"),
    [
        ("cors_allowed_origins", "CORS_ALLOWED_ORIGINS"),
        ("oidc_allowed_redirect_origins", "OIDC_ALLOWED_REDIRECT_ORIGINS"),
    ],
)
@pytest.mark.parametrize(
    "bad_origins",
    [
        "",
        "   ",
        " , , ",
        "*",
        "http://app.aegisgraph.example",
        "http://localhost:5173",
        "HTTPS://app.aegisgraph.example",
        "https://*.aegisgraph.example",
        "https://app.aegisgraph.example, https://*.aegisgraph.example",
        "https://app.aegisgraph.example/",
        "https://app.aegisgraph.example/callback",
        "https://app.aegisgraph.example?next=/",
        "https://app.aegisgraph.example#frag",
        "https://app.aegisgraph.example https://other.example",
        "https://user:pass@app.aegisgraph.example",
        "https://",
        "https://.aegisgraph.example",
        "https://aegisgraph.example:",
        "https://aegisgraph.example:0",
        "https://aegisgraph.example:99999",
        "https://bad_host.aegisgraph.example",
        "https://[not-ipv6]",
        "https://[2001:db8::zzzz]",
        f"https://{'a' * 254}",
    ],
)
def test_api_rejects_insecure_or_malformed_origins_in_staging_and_production(
    env: str, field_name: str, expected_match: str, bad_origins: str
) -> None:
    kwargs = _prod_api_kwargs(env)
    kwargs[field_name] = bad_origins
    with pytest.raises(ValidationError, match=expected_match):
        ApiSettings(_env_file=None, **kwargs)


@pytest.mark.parametrize("env", ["staging", "production"])
def test_api_accepts_strict_https_origins_including_ports_and_ipv6(env: str) -> None:
    kwargs = _prod_api_kwargs(env)
    origins = "https://app.aegisgraph.example, https://admin.aegisgraph.example:8443, https://[::1]:8443"
    kwargs["cors_allowed_origins"] = origins
    kwargs["oidc_allowed_redirect_origins"] = origins
    settings = ApiSettings(_env_file=None, **kwargs)
    assert settings.cors_allowed_origins_list == [
        "https://app.aegisgraph.example",
        "https://admin.aegisgraph.example:8443",
        "https://[::1]:8443",
    ]


@pytest.mark.parametrize("env", ["staging", "production"])
def test_postgres_role_preserves_exact_case_for_allowlist(env: str) -> None:
    for settings_cls, builder, field_name, wrong_case_role, expected_match in (
        (ApiSettings, _prod_api_kwargs, "database_url", "Aegis_App", "DATABASE_URL"),
        (ApiSettings, _prod_api_kwargs, "database_url", "AEGIS_APP", "DATABASE_URL"),
        (WorkerIngestSettings, _prod_ingest_kwargs, "database_url", "Aegis_App", "DATABASE_URL"),
        (
            WorkerOutboxSettings,
            _prod_outbox_kwargs,
            "database_outbox_url",
            "Aegis_Outbox_Relay",
            "DATABASE_OUTBOX_URL",
        ),
        (
            AdminCliSettings,
            _prod_admin_cli_kwargs,
            "database_admin_url",
            "Aegis_Admin",
            "DATABASE_ADMIN_URL",
        ),
    ):
        kwargs = {
            **builder(env),
            field_name: f"postgresql+asyncpg://{wrong_case_role}:prod-secret@db:5432/aegis",
        }
        with pytest.raises(ValidationError, match=expected_match):
            settings_cls(_env_file=None, **kwargs)


@pytest.mark.parametrize("env", ["development", "staging", "production"])
@pytest.mark.parametrize("blocked_role", ["POSTGRES", "Root", "RDSADMIN", "AEGIS_ADMIN"])
def test_postgres_role_blocks_uppercase_and_mixed_case_forbidden_roles(
    env: str, blocked_role: str
) -> None:
    url = f"postgresql+asyncpg://{blocked_role}:prod-secret@db:5432/aegis"
    kwargs = (
        {"environment": "development", "database_url": url}
        if env == "development"
        else {**_prod_api_kwargs(env), "database_url": url}
    )
    with pytest.raises(ValidationError, match="DATABASE_URL"):
        ApiSettings(_env_file=None, **kwargs)


@pytest.mark.parametrize("env", ["development", "staging", "production"])
@pytest.mark.parametrize(
    "pin",
    [
        f"gpt-4o-2024-11-20@sha256:{VALID_SHA}",
        f"custom-hosted-model@sha256:{VALID_SHA}",
        f"openai:gpt-4o-2024-11-20@sha256:{VALID_SHA}",
    ],
)
def test_validate_model_pin_accepts_unprefixed_and_prefixed_hosted_digest_pins(
    env: Environment, pin: str
) -> None:
    assert validate_model_pin(pin, role="LLM_MODEL_SYNTH", environment=env) == pin


def test_validate_model_pin_unprefixed_digest_edge_cases() -> None:
    placeholder_pin = "custom-hosted-model@sha256:REPLACE_WITH_DIGEST"
    assert (
        validate_model_pin(placeholder_pin, role="LLM_MODEL_FAST", environment="development")
        == placeholder_pin
    )
    for env in ("staging", "production"):
        with pytest.raises(ValueError, match="REPLACE_WITH_DIGEST"):
            validate_model_pin(placeholder_pin, role="LLM_MODEL_FAST", environment=env)

    for bad_pin in (
        f"@sha256:{VALID_SHA}",
        f"openai:@sha256:{VALID_SHA}",
        f"local:@sha256:{VALID_SHA}",
        "gpt-4o-2024-11-20@sha256:not-a-valid-hex-digest",
        "custom-hosted-model@sha256:1234",
    ):
        with pytest.raises(ValueError):
            validate_model_pin(bad_pin, role="LLM_MODEL_FAST", environment="development")

