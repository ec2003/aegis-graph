"""Per-service and per-role Pydantic BaseSettings for AegisGraph.

Authoritative variable names and defaults live in `.env.example` and are
indexed in `docs/Source Code Documentation.md` §6.3. Model pinning rules are
governed by ADR-0005; split Redis and auth invariants by ADR-0012 and ADR-0013;
DuckDB isolation and v1 microVM deferral by ADR-0010.
"""

from __future__ import annotations

import ipaddress
import json
import re
from typing import Literal, Self
from urllib.parse import unquote, urlsplit

from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["development", "staging", "production"]
LogFormat = Literal["auto", "json", "console"]
KmsProvider = Literal["aws", "gcp", "vault", "local"]
LlmProvider = Literal["openai", "azure-openai", "anthropic", "vertex", "self-hosted"]
EmailProvider = Literal["console", "smtp", "webhook"]
JwtAlgorithm = Literal["EdDSA", "RS256"]
CookieSameSite = Literal["lax", "strict"]

_VALID_LLM_PROVIDERS: frozenset[str] = frozenset(
    {"openai", "azure-openai", "anthropic", "vertex", "self-hosted"}
)

# Known floating provider aliases banned by ADR-0005.
_FLOATING_MODEL_ALIASES: frozenset[str] = frozenset(
    {
        "gpt-4",
        "gpt-4-turbo",
        "gpt-4o",
        "gpt-4o-mini",
        "gpt-4.1",
        "gpt-4.1-mini",
        "gpt-4.1-nano",
        "gpt-3.5-turbo",
        "o1",
        "o1-mini",
        "o3",
        "o3-mini",
        "o4-mini",
        "text-embedding-3-large",
        "text-embedding-3-small",
        "text-embedding-ada-002",
        "claude-sonnet",
        "claude-opus",
        "claude-haiku",
        "claude-sonnet-latest",
        "claude-opus-latest",
        "claude-haiku-latest",
        "claude-3-5-sonnet-latest",
        "claude-3-7-sonnet-latest",
        "gemini-flash",
        "gemini-pro",
        "gemini-1.5-flash",
        "gemini-1.5-pro",
        "gemini-2.0-flash",
        "gemini-2.5-flash",
        "gemini-2.5-pro",
    }
)

_FLOATING_SUFFIX_RE = re.compile(
    r"(?:[-:@](?:latest|preview|exp|experimental|beta|alpha|stable|auto))$",
    re.IGNORECASE,
)
_SHA256_PIN_RE = re.compile(r"@sha256:([0-9a-f]{64}|REPLACE_WITH_DIGEST)$")
_DATED_SNAPSHOT_RE = re.compile(r"(?:-\d{4}-\d{2}-\d{2}|-\d{8}|-\d{3})$")


def validate_model_pin(
    value: str,
    *,
    role: str = "model",
    environment: Environment = "development",
) -> str:
    """Validate an immutable ADR-0005 model identifier, failing closed on aliases.

    Hosted models must carry a dated snapshot (e.g. ``-2024-07-18`` or ``-20250514``),
    numbered snapshot (e.g. ``-001``), or ``@sha256:<64-hex>`` digest.
    Local weight pins (``local:...``) must carry ``@sha256:<64-hex>`` (with
    ``REPLACE_WITH_DIGEST`` permitted only in ``development``).
    """
    pin = value.strip()
    if not pin:
        raise ValueError(f"{role} must be a non-empty immutable model pin (ADR-0005).")

    if any(ch.isspace() for ch in pin):
        raise ValueError(f"{role} must not contain whitespace: {pin!r}.")

    sha_match = _SHA256_PIN_RE.search(pin)
    if sha_match:
        pin_without_digest = pin[: sha_match.start()]
        digest: str | None = sha_match.group(1)
    else:
        if "@sha256:" in pin.lower():
            raise ValueError(
                f"{role} has an invalid @sha256 digest in {pin!r}; "
                "expected 64 lowercase hex characters (ADR-0005)."
            )
        pin_without_digest = pin
        digest = None

    provider_prefix = ""
    model_body = pin_without_digest
    if ":" in pin_without_digest:
        prefix, rest = pin_without_digest.split(":", 1)
        if not prefix or not rest:
            raise ValueError(f"{role} has malformed provider prefix: {pin!r}.")
        provider_prefix = prefix.lower()
        model_body = rest

    if not model_body:
        raise ValueError(f"{role} must specify a non-empty model name: {pin!r}.")

    if digest is not None:
        if digest == "REPLACE_WITH_DIGEST" and environment != "development":
            raise ValueError(
                f"{role} uses placeholder digest REPLACE_WITH_DIGEST; "
                f"a 64-hex sha256 digest is required in {environment} (ADR-0005)."
            )
        return pin

    normalized_body = model_body.lower()
    if normalized_body in _FLOATING_MODEL_ALIASES or _FLOATING_SUFFIX_RE.search(normalized_body):
        raise ValueError(
            f"{role} uses forbidden floating alias {pin!r}; "
            "pin to a dated snapshot or @sha256 digest (ADR-0005)."
        )

    if provider_prefix == "local":
        raise ValueError(
            f"{role} is a local weight pin and must include @sha256:<digest>: {pin!r}."
        )

    if not _DATED_SNAPSHOT_RE.search(model_body):
        raise ValueError(
            f"{role} appears to be an undated hosted alias {pin!r}; "
            "pin to an explicit dated snapshot or @sha256 digest (ADR-0005)."
        )

    return pin


_PLACEHOLDER_SECRETS: frozenset[str] = frozenset({"", "change-me", "minioadmin"})
_SUPERUSER_ROLES: frozenset[str] = frozenset(
    {"postgres", "rdsadmin", "cloudsqlsuperuser", "root"}
)
_API_INGEST_ALLOWED_ROLES: frozenset[str] = frozenset({"aegis_app"})
_OUTBOX_ALLOWED_ROLES: frozenset[str] = frozenset({"aegis_outbox_relay"})
_ADMIN_CLI_ALLOWED_ROLES: frozenset[str] = frozenset({"aegis_admin"})
_API_INGEST_FORBIDDEN_ROLES: frozenset[str] = frozenset(
    {"aegis_admin", "aegis_migrator", "aegis_outbox_relay"}
)
_OUTBOX_FORBIDDEN_ROLES: frozenset[str] = frozenset(
    {"aegis_admin", "aegis_migrator", "aegis_app"}
)
_ADMIN_CLI_FORBIDDEN_ROLES: frozenset[str] = frozenset(
    {"aegis_app", "aegis_outbox_relay", "aegis_migrator"}
)
_PEM_PRIVATE_KEY_RE = re.compile(
    r"^-----BEGIN ([A-Z0-9 ]*PRIVATE KEY)-----\s+\S[\s\S]*?\s+-----END \1-----$"
)
_HOSTNAME_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$", re.IGNORECASE)


def _validate_non_empty_url(value: str, field_name: str, expected_prefixes: tuple[str, ...]) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be empty.")
    if not any(cleaned.startswith(prefix) for prefix in expected_prefixes):
        allowed = ", ".join(expected_prefixes)
        raise ValueError(f"{field_name} must start with one of ({allowed}); got {cleaned!r}.")
    return cleaned


def _validate_split_redis(
    redis_url: str,
    redis_auth_url: str,
    *,
    ephemeral_field_name: str = "REDIS_URL",
) -> None:
    """Enforce distinct Redis instances for volatile-lru cache vs. noeviction auth (ADR-0013)."""
    cache_parsed = urlsplit(redis_url.strip())
    auth_parsed = urlsplit(redis_auth_url.strip())
    cache_endpoint = ((cache_parsed.hostname or "").lower(), cache_parsed.port or 6379)
    auth_endpoint = ((auth_parsed.hostname or "").lower(), auth_parsed.port or 6379)
    if redis_url.strip() == redis_auth_url.strip() or cache_endpoint == auth_endpoint:
        raise ValueError(
            "REDIS_AUTH_URL must point to a dedicated persistent noeviction Redis instance "
            f"(distinct host:port) separate from ephemeral {ephemeral_field_name} (ADR-0013)."
        )


def _validate_postgres_role(
    database_url: str,
    *,
    field_name: str,
    environment: Environment,
    allowed_roles: frozenset[str],
    forbidden_roles: frozenset[str],
) -> None:
    """Reject empty, privileged, or mismatched PostgreSQL roles on service connections (I-2)."""
    parsed = urlsplit(database_url.strip())
    username = unquote(parsed.username or "").strip()
    if not username:
        raise ValueError(
            f"{field_name} must specify an explicit PostgreSQL role username in "
            f"{environment} (I-2)."
        )
    blocked = {role.lower() for role in (set(forbidden_roles) | _SUPERUSER_ROLES)}
    if username.lower() in blocked:
        raise ValueError(
            f"{field_name} must not use PostgreSQL role {username!r} in {environment} (I-2)."
        )
    if environment != "development" and username not in allowed_roles:
        expected = ", ".join(sorted(allowed_roles))
        raise ValueError(
            f"{field_name} must use an allowlisted PostgreSQL role ({expected}) in "
            f"{environment}; got {username!r} (I-2)."
        )


def _validate_non_dev_secret(
    value: str | SecretStr,
    *,
    field_name: str,
    environment: Environment,
) -> None:
    """Reject empty or placeholder credentials in staging/production."""
    if environment == "development":
        return
    raw = value.get_secret_value() if isinstance(value, SecretStr) else value
    if raw.strip().lower() in _PLACEHOLDER_SECRETS:
        raise ValueError(
            f"{field_name} must be a non-placeholder credential in {environment}."
        )


def _validate_jwt_private_key_pem(
    value: SecretStr,
    *,
    environment: Environment,
) -> None:
    """Validate non-placeholder PEM private key structure in staging/production (ADR-0012)."""
    if environment == "development":
        return
    _validate_non_dev_secret(
        value,
        field_name="JWT_LOCAL_PRIVATE_KEY_PEM",
        environment=environment,
    )
    pem = value.get_secret_value().strip()
    if not _PEM_PRIVATE_KEY_RE.fullmatch(pem):
        raise ValueError(
            "JWT_LOCAL_PRIVATE_KEY_PEM must be a valid PEM private key block "
            f"('-----BEGIN ... PRIVATE KEY-----' ... '-----END ... PRIVATE KEY-----') "
            f"in {environment} (ADR-0012)."
        )


def _validate_jwt_public_jwks_json(
    value: str,
    *,
    environment: Environment,
) -> None:
    """Validate non-placeholder JSON JWKS object with a non-empty 'keys' list."""
    if environment == "development":
        return
    _validate_non_dev_secret(
        value,
        field_name="JWT_LOCAL_PUBLIC_JWKS_JSON",
        environment=environment,
    )
    try:
        parsed = json.loads(value.strip())
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"JWT_LOCAL_PUBLIC_JWKS_JSON must be valid JSON in {environment} (ADR-0012)."
        ) from exc
    keys = parsed.get("keys") if isinstance(parsed, dict) else None
    if (
        not isinstance(parsed, dict)
        or not isinstance(keys, list)
        or len(keys) == 0
        or not all(isinstance(k, dict) for k in keys)
    ):
        raise ValueError(
            "JWT_LOCAL_PUBLIC_JWKS_JSON must be a JSON object with a non-empty 'keys' "
            f"list of JWK objects in {environment} (ADR-0012)."
        )


def _is_valid_hostname(hostname: str) -> bool:
    if not hostname or len(hostname) > 253:
        return False
    if ":" in hostname:
        try:
            ipaddress.ip_address(hostname)
        except ValueError:
            return False
        return True
    return all(_HOSTNAME_LABEL_RE.fullmatch(label) is not None for label in hostname.split("."))


def _validate_non_dev_origins(
    origins: list[str],
    *,
    field_name: str,
    environment: Environment,
) -> None:
    """Require non-empty strict https:// origin list with valid hostnames and no wildcards."""
    if environment == "development":
        return
    if not origins:
        raise ValueError(
            f"{field_name} must contain at least one explicit https:// origin in {environment}."
        )
    for origin in origins:
        if "*" in origin:
            raise ValueError(
                f"{field_name} must not contain wildcard '*' in {environment}; got {origin!r}."
            )
        if any(ch.isspace() for ch in origin):
            raise ValueError(
                f"{field_name} must not contain whitespace within an origin in {environment}; "
                f"got {origin!r}."
            )
        try:
            parsed = urlsplit(origin)
            port = parsed.port
        except ValueError as exc:
            raise ValueError(
                f"{field_name} contains an invalid origin URL in {environment}: {origin!r}."
            ) from exc
        if (
            not origin.startswith("https://")
            or parsed.scheme != "https"
            or not parsed.netloc
            or parsed.netloc.endswith(":")
            or parsed.username is not None
            or parsed.password is not None
            or not _is_valid_hostname(parsed.hostname or "")
            or (port is not None and port == 0)
            or parsed.path
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError(
                f"{field_name} entries must be bare https:// origins (scheme + host[:port] "
                f"with no path, query, fragment, userinfo, or wildcard) in {environment}; "
                f"got {origin!r}."
            )


def _validate_postgres_password(
    database_url: str,
    *,
    field_name: str,
    environment: Environment,
) -> None:
    """Reject empty or placeholder PostgreSQL URL passwords in staging/production."""
    if environment == "development":
        return
    parsed = urlsplit(database_url.strip())
    password = unquote(parsed.password or "").strip().lower()
    if password in _PLACEHOLDER_SECRETS:
        raise ValueError(
            f"{field_name} must not use an empty or placeholder password in {environment}."
        )


def _validate_non_dev_llm(
    *,
    environment: Environment,
    llm_api_key: SecretStr,
    embedding_api_key: SecretStr,
) -> None:
    if environment == "development":
        return
    _validate_non_dev_secret(llm_api_key, field_name="LLM_API_KEY", environment=environment)
    embed_val = embedding_api_key.get_secret_value().strip().lower()
    if embed_val and embed_val in _PLACEHOLDER_SECRETS:
        raise ValueError(
            f"EMBEDDING_API_KEY must be a non-placeholder credential in {environment}."
        )


def _validate_non_dev_email(
    *,
    environment: Environment,
    email_provider: EmailProvider,
    smtp_use_tls: bool,
    smtp_user: str,
    smtp_password: SecretStr,
    email_webhook_url: str,
    email_webhook_secret: SecretStr,
) -> None:
    if environment != "development":
        if email_provider == "smtp":
            if not smtp_use_tls:
                raise ValueError(
                    f"SMTP_USE_TLS must be true in {environment} when EMAIL_PROVIDER='smtp'."
                )
            if smtp_user.strip():
                _validate_non_dev_secret(
                    smtp_password, field_name="SMTP_PASSWORD", environment=environment
                )
            elif smtp_password.get_secret_value().strip().lower() in (
                _PLACEHOLDER_SECRETS - {""}
            ):
                raise ValueError(
                    f"SMTP_PASSWORD must be a non-placeholder credential in {environment}."
                )
        if email_provider == "webhook":
            if not email_webhook_url.strip().startswith("https://"):
                raise ValueError(
                    f"EMAIL_WEBHOOK_URL must use https:// in {environment} when "
                    "EMAIL_PROVIDER='webhook'."
                )
            _validate_non_dev_secret(
                email_webhook_secret,
                field_name="EMAIL_WEBHOOK_SECRET",
                environment=environment,
            )


def _validate_dev_seed_admin(
    *,
    dev_seed_admin_enabled: bool,
    environment: Environment,
) -> None:
    """Reject DEV_SEED_ADMIN_ENABLED=true outside development (ADR-0012)."""
    if dev_seed_admin_enabled and environment != "development":
        raise ValueError(
            "DEV_SEED_ADMIN_ENABLED=true is allowed ONLY when ENVIRONMENT=development (ADR-0012)."
        )


def _validate_non_dev_s3_kms(
    *,
    environment: Environment,
    kms_provider: KmsProvider,
    s3_access_key: str,
    s3_secret_key: SecretStr,
    audit_kms_key_id: str | None = None,
) -> None:
    if environment != "development":
        if kms_provider == "local":
            raise ValueError(
                f"KMS_PROVIDER='local' is allowed ONLY in development, not {environment}."
            )
        _validate_non_dev_secret(
            s3_access_key, field_name="S3_ACCESS_KEY", environment=environment
        )
        _validate_non_dev_secret(
            s3_secret_key, field_name="S3_SECRET_KEY", environment=environment
        )
        if (
            audit_kms_key_id is not None
            and audit_kms_key_id.strip().lower() in _PLACEHOLDER_SECRETS
        ):
            raise ValueError(
                f"AUDIT_KMS_KEY_ID is required in {environment} for WORM audit encryption (I-9)."
            )


class _BaseAegisSettings(BaseSettings):
    """Shared runtime and observability settings common to all workloads."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    environment: Environment = "development"
    log_level: str = "INFO"
    log_format: LogFormat = "auto"
    log_trust_traceparent: bool = False
    log_redaction_strict: bool = False

    langfuse_host: str = "http://localhost:3000"
    langfuse_public_key: str = ""
    langfuse_secret_key: SecretStr = SecretStr("")
    otel_exporter_otlp_endpoint: str = ""


class _S3KmsMixin(BaseModel):
    """Object storage and KMS configuration for workloads touching S3/MinIO or KMS."""

    s3_endpoint: str = "http://localhost:9000"
    s3_bucket: str = "aegis-store"
    s3_region: str = "us-east-1"
    s3_access_key: str = "minioadmin"
    s3_secret_key: SecretStr = SecretStr("minioadmin")
    kms_provider: KmsProvider = "local"
    kms_endpoint: str = ""
    kms_key_policy: str = "per-tenant"

    @field_validator("kms_key_policy")
    @classmethod
    def _validate_kms_key_policy(cls, value: str) -> str:
        if value != "per-tenant":
            raise ValueError(
                "KMS_KEY_POLICY must be 'per-tenant' to uphold crypto-shredding (NFR-06)."
            )
        return value


class _EmailMixin(BaseModel):
    """Transactional email adapter configuration (ADR-0013)."""

    email_provider: EmailProvider = "console"
    smtp_host: str = "localhost"
    smtp_port: int = Field(default=1025, ge=1, le=65535)
    smtp_user: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_use_tls: bool = True
    smtp_from_address: str = "no-reply@aegisgraph.internal"
    email_webhook_url: str = ""
    email_webhook_secret: SecretStr = SecretStr("")

    @model_validator(mode="after")
    def _validate_email_provider(self) -> Self:
        if self.email_provider == "webhook":
            if not self.email_webhook_url.strip():
                raise ValueError("EMAIL_WEBHOOK_URL is required when EMAIL_PROVIDER=webhook.")
            if not self.email_webhook_url.strip().startswith(("http://", "https://")):
                raise ValueError(
                    "EMAIL_WEBHOOK_URL must start with http:// or https:// when "
                    "EMAIL_PROVIDER=webhook."
                )
            if not self.email_webhook_secret.get_secret_value().strip():
                raise ValueError("EMAIL_WEBHOOK_SECRET is required when EMAIL_PROVIDER=webhook.")
        return self


class _LlmGatewayMixin(BaseModel):
    """Provider-agnostic LLM gateway configuration (ADR-0005 §3)."""

    llm_provider: LlmProvider = "openai"
    llm_api_key: SecretStr = SecretStr("change-me")
    llm_base_url: str = ""
    llm_request_timeout_seconds: int = Field(default=120, ge=1, le=600)
    llm_zero_data_retention: bool = True
    embedding_provider: str = ""
    embedding_api_key: SecretStr = SecretStr("")
    embedding_dimensions: int = Field(default=1024, ge=64, le=4096)

    @field_validator("embedding_provider")
    @classmethod
    def _validate_embedding_provider(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if cleaned and cleaned not in _VALID_LLM_PROVIDERS:
            allowed = ", ".join(sorted(_VALID_LLM_PROVIDERS))
            raise ValueError(
                f"EMBEDDING_PROVIDER must be empty or one of ({allowed}); got {value!r}."
            )
        return cleaned


class ApiSettings(_BaseAegisSettings, _S3KmsMixin, _EmailMixin, _LlmGatewayMixin):
    """Configuration for `rag-api` (lightweight FastAPI + SSE service, zero ML weights).

    Role-scoped to `DATABASE_URL` (`aegis_app`, zero BYPASSRLS) and split Redis
    (`REDIS_URL` volatile-lru cache + `REDIS_AUTH_URL` noeviction auth state).
    """

    api_port: int = Field(default=8000, ge=1, le=65535)
    api_public_base_url: str = "http://localhost:8000"
    frontend_app_url: str = "http://localhost:5173"

    # PostgreSQL (aegis_app only; never DATABASE_OUTBOX_URL or DATABASE_ADMIN_URL)
    database_url: str = "postgresql+asyncpg://aegis_app:change-me@localhost:5432/aegis"
    database_pool_size: int = Field(default=10, ge=1, le=200)
    database_statement_timeout_ms: int = Field(default=5000, ge=100, le=60000)

    # Neo4j projection store
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "aegis"
    neo4j_password: SecretStr = SecretStr("change-me")

    # Split Redis stores (ADR-0013)
    redis_url: str = "redis://localhost:6379/0"
    redis_auth_url: str = "redis://localhost:6380/0"
    cache_tool_ttl_seconds: int = Field(default=86400, ge=60)
    cache_semantic_ttl_seconds: int = Field(default=43200, ge=60)
    cache_semantic_similarity_threshold: float = Field(default=0.96, ge=0.5, le=1.0)

    # Presigned URLs & platform WORM audit KMS key (I-9)
    presign_upload_ttl_seconds: int = Field(default=300, ge=30, le=3600)
    presign_parquet_ttl_seconds: int = Field(default=60, ge=10, le=300)
    audit_kms_key_id: str = ""

    # Synchronous ML inference RPC (ADR-0013)
    ml_inference_url: str = "http://localhost:8001"
    ml_inference_timeout_seconds: int = Field(default=5, ge=1, le=60)

    # Pinned model roles (ADR-0005)
    llm_model_fast: str = "openai:gpt-4o-mini-2024-07-18"
    llm_model_synth: str = "openai:gpt-4.1-2025-04-14"
    nli_model: str = "local:deberta-v3-large-mnli-fever-anli@sha256:REPLACE_WITH_DIGEST"
    embedding_model: str = "openai:text-embedding-3-large-2024-02-01"
    vlm_model: str = "openai:gpt-4o-2024-11-20"
    reranker_model: str = "local:bge-reranker-v2-m3@sha256:REPLACE_WITH_DIGEST"
    eval_judge_model: str = "openai:gpt-4.1-2025-04-14"

    # Agent budgets & FinOps (NFR-05, Invariant I-10)
    agent_max_iterations: int = Field(default=3, ge=1, le=10)
    agent_max_tokens: int = Field(default=32000, ge=1000)
    agent_max_tool_calls: int = Field(default=10, ge=1, le=50)
    tenant_tpm_limit: int = Field(default=100000, ge=1000)
    tenant_rpm_limit: int = Field(default=600, ge=1)

    # Ingestion / PII Vault API-side settings
    ontology_version: str = "2026-01"
    quarantine_max_upload_bytes: int = Field(default=52428800, ge=1024)
    pii_vault_enabled: bool = False
    pii_vault_kms_key_id: str = ""

    # DuckDB SQL sandbox (ADR-0010, Invariant I-5)
    duckdb_statement_timeout_ms: int = Field(default=5000, ge=100, le=30000)
    duckdb_row_limit: int = Field(default=1000, ge=1, le=10000)
    duckdb_memory_limit_mb: int = Field(default=512, ge=64, le=4096)
    duckdb_max_table_bytes: int = Field(default=134217728, ge=1024)
    sandbox_microvm_provider: str = "disabled"

    # Authentication & CORS (ADR-0012 / ADR-0013)
    jwt_local_algorithm: JwtAlgorithm = "EdDSA"
    jwt_local_issuer: str = "https://api.aegisgraph.internal"
    jwt_local_audience: str = "aegisgraph-api"
    jwt_local_key_id: str = "2026-12-primary"
    jwt_local_private_key_pem: SecretStr = SecretStr("")
    jwt_local_public_jwks_json: str = ""
    jwt_access_ttl_seconds: int = Field(default=900, ge=60, le=3600)
    break_glass_session_ttl_seconds: int = Field(default=3600, ge=300, le=3600)
    refresh_token_ttl_seconds: int = Field(default=604800, ge=300)
    refresh_token_absolute_ttl_seconds: int = Field(default=2592000, ge=3600)
    invite_token_ttl_seconds: int = Field(default=259200, ge=300)
    bootstrap_invite_ttl_seconds: int = Field(default=86400, ge=300)
    password_reset_ttl_seconds: int = Field(default=3600, ge=300)
    login_max_failed_attempts: int = Field(default=5, ge=1, le=20)
    login_lockout_seconds: int = Field(default=900, ge=60)
    preauth_ip_rpm_limit: int = Field(default=60, ge=1)
    argon2_max_concurrency: int = Field(default=4, ge=1, le=64)
    auth_hmac_pepper: SecretStr = SecretStr("change-me")
    auth_cookie_secure: bool = True
    auth_cookie_samesite: CookieSameSite = "lax"
    dev_seed_admin_enabled: bool = False
    cors_allowed_origins: str = "http://localhost:5173"
    oidc_allowed_redirect_origins: str = "http://localhost:5173"

    @property
    def cors_allowed_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]

    @property
    def oidc_allowed_redirect_origins_list(self) -> list[str]:
        return [o.strip() for o in self.oidc_allowed_redirect_origins.split(",") if o.strip()]

    @model_validator(mode="after")
    def _validate_api_invariants(self) -> Self:
        _validate_non_empty_url(self.database_url, "DATABASE_URL", ("postgresql",))
        _validate_postgres_role(
            self.database_url,
            field_name="DATABASE_URL",
            environment=self.environment,
            allowed_roles=_API_INGEST_ALLOWED_ROLES,
            forbidden_roles=_API_INGEST_FORBIDDEN_ROLES,
        )
        _validate_postgres_password(
            self.database_url,
            field_name="DATABASE_URL",
            environment=self.environment,
        )
        _validate_non_dev_secret(
            self.neo4j_password,
            field_name="NEO4J_PASSWORD",
            environment=self.environment,
        )
        _validate_non_empty_url(self.redis_url, "REDIS_URL", ("redis://", "rediss://"))
        _validate_non_empty_url(self.redis_auth_url, "REDIS_AUTH_URL", ("redis://", "rediss://"))
        _validate_split_redis(self.redis_url, self.redis_auth_url)

        if self.sandbox_microvm_provider != "disabled":
            raise ValueError(
                "SANDBOX_MICROVM_PROVIDER must be 'disabled' in v1; in-process Python "
                "and microVM execution are forbidden in v1 (ADR-0010)."
            )

        if self.environment in ("staging", "production") and not self.auth_cookie_secure:
            raise ValueError(
                f"AUTH_COOKIE_SECURE must be true in {self.environment} (ADR-0012)."
            )
        _validate_jwt_private_key_pem(
            self.jwt_local_private_key_pem,
            environment=self.environment,
        )
        _validate_jwt_public_jwks_json(
            self.jwt_local_public_jwks_json,
            environment=self.environment,
        )
        _validate_non_dev_secret(
            self.auth_hmac_pepper,
            field_name="AUTH_HMAC_PEPPER",
            environment=self.environment,
        )
        _validate_non_dev_origins(
            self.cors_allowed_origins_list,
            field_name="CORS_ALLOWED_ORIGINS",
            environment=self.environment,
        )
        _validate_non_dev_origins(
            self.oidc_allowed_redirect_origins_list,
            field_name="OIDC_ALLOWED_REDIRECT_ORIGINS",
            environment=self.environment,
        )

        _validate_dev_seed_admin(
            dev_seed_admin_enabled=self.dev_seed_admin_enabled,
            environment=self.environment,
        )

        _validate_non_dev_s3_kms(
            environment=self.environment,
            kms_provider=self.kms_provider,
            s3_access_key=self.s3_access_key,
            s3_secret_key=self.s3_secret_key,
            audit_kms_key_id=self.audit_kms_key_id,
        )
        _validate_non_dev_llm(
            environment=self.environment,
            llm_api_key=self.llm_api_key,
            embedding_api_key=self.embedding_api_key,
        )
        _validate_non_dev_email(
            environment=self.environment,
            email_provider=self.email_provider,
            smtp_use_tls=self.smtp_use_tls,
            smtp_user=self.smtp_user,
            smtp_password=self.smtp_password,
            email_webhook_url=self.email_webhook_url,
            email_webhook_secret=self.email_webhook_secret,
        )

        for field_name in (
            "llm_model_fast",
            "llm_model_synth",
            "nli_model",
            "embedding_model",
            "vlm_model",
            "reranker_model",
            "eval_judge_model",
        ):
            setattr(
                self,
                field_name,
                validate_model_pin(
                    getattr(self, field_name),
                    role=field_name.upper(),
                    environment=self.environment,
                ),
            )

        return self


class WorkerIngestSettings(_BaseAegisSettings, _S3KmsMixin, _LlmGatewayMixin):
    """Configuration for `rag-worker-ingest` (`queue_heavy`, Docling/VLM ingestion).

    Role-scoped to `DATABASE_URL` (`aegis_app`), ephemeral `REDIS_URL`, and `quarantine-clamav`.
    Explicitly excludes `DATABASE_OUTBOX_URL`, `DATABASE_ADMIN_URL`, `REDIS_AUTH_URL`, and
    `AUDIT_KMS_KEY_ID` (ingestion workers never export WORM audit logs).
    """

    database_url: str = "postgresql+asyncpg://aegis_app:change-me@localhost:5432/aegis"
    database_pool_size: int = Field(default=10, ge=1, le=200)
    database_statement_timeout_ms: int = Field(default=5000, ge=100, le=60000)

    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"
    queue_heavy_concurrency: int = Field(default=2, ge=1, le=64)

    ml_inference_url: str = "http://localhost:8001"
    ml_inference_timeout_seconds: int = Field(default=5, ge=1, le=60)

    # Pinned model roles used during ingestion (zero local Presidio weights)
    llm_model_fast: str = "openai:gpt-4o-mini-2024-07-18"
    llm_model_synth: str = "openai:gpt-4.1-2025-04-14"
    embedding_model: str = "openai:text-embedding-3-large-2024-02-01"
    vlm_model: str = "openai:gpt-4o-2024-11-20"

    # Ingestion, quarantine & PII vault
    parser_version: str = "docling-2.0.0"
    ontology_version: str = "2026-01"
    quarantine_decompression_ratio_max: int = Field(default=100, ge=1, le=1000)
    quarantine_max_upload_bytes: int = Field(default=52428800, ge=1024)
    clamav_host: str = "localhost"
    clamav_port: int = Field(default=3310, ge=1, le=65535)
    pii_vault_enabled: bool = False
    pii_vault_kms_key_id: str = ""

    @model_validator(mode="after")
    def _validate_ingest_invariants(self) -> Self:
        _validate_non_empty_url(self.database_url, "DATABASE_URL", ("postgresql",))
        _validate_postgres_role(
            self.database_url,
            field_name="DATABASE_URL",
            environment=self.environment,
            allowed_roles=_API_INGEST_ALLOWED_ROLES,
            forbidden_roles=_API_INGEST_FORBIDDEN_ROLES,
        )
        _validate_postgres_password(
            self.database_url,
            field_name="DATABASE_URL",
            environment=self.environment,
        )
        _validate_non_empty_url(self.redis_url, "REDIS_URL", ("redis://", "rediss://"))
        _validate_non_empty_url(
            self.celery_broker_url, "CELERY_BROKER_URL", ("redis://", "rediss://")
        )
        _validate_non_empty_url(
            self.celery_result_backend, "CELERY_RESULT_BACKEND", ("redis://", "rediss://")
        )
        _validate_non_dev_s3_kms(
            environment=self.environment,
            kms_provider=self.kms_provider,
            s3_access_key=self.s3_access_key,
            s3_secret_key=self.s3_secret_key,
        )
        _validate_non_dev_llm(
            environment=self.environment,
            llm_api_key=self.llm_api_key,
            embedding_api_key=self.embedding_api_key,
        )
        for field_name in (
            "llm_model_fast",
            "llm_model_synth",
            "embedding_model",
            "vlm_model",
        ):
            setattr(
                self,
                field_name,
                validate_model_pin(
                    getattr(self, field_name),
                    role=field_name.upper(),
                    environment=self.environment,
                ),
            )
        return self


class WorkerOutboxSettings(_BaseAegisSettings, _S3KmsMixin, _EmailMixin, _LlmGatewayMixin):
    """Configuration for `rag-worker-outbox` (`queue_fast`, outbox relay, reconciler, DSAR).

    Role-scoped to `DATABASE_OUTBOX_URL` (`aegis_outbox_relay`, no BYPASSRLS) and split Redis
    (`REDIS_URL` + `REDIS_AUTH_URL`). Explicitly excludes `DATABASE_URL`, `DATABASE_ADMIN_URL`,
    and ClamAV/untrusted parsing settings.
    """

    database_outbox_url: str = (
        "postgresql+asyncpg://aegis_outbox_relay:change-me@localhost:5432/aegis"
    )
    database_pool_size: int = Field(default=10, ge=1, le=200)
    database_statement_timeout_ms: int = Field(default=5000, ge=100, le=60000)

    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "aegis"
    neo4j_password: SecretStr = SecretStr("change-me")

    redis_url: str = "redis://localhost:6379/0"
    redis_auth_url: str = "redis://localhost:6380/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"
    queue_fast_concurrency: int = Field(default=4, ge=1, le=64)
    outbox_poll_interval_seconds: int = Field(default=2, ge=1, le=300)
    acl_expiry_poll_interval_seconds: int = Field(default=60, ge=5, le=3600)
    reconciler_cron: str = "0 2 * * *"

    # Platform WORM audit KMS key for 7-year security_audit_logs archival (I-9)
    audit_kms_key_id: str = ""

    # Pinned model roles for async opt-in Leiden community summaries (ADR-0004)
    llm_model_fast: str = "openai:gpt-4o-mini-2024-07-18"
    llm_model_synth: str = "openai:gpt-4.1-2025-04-14"
    embedding_model: str = "openai:text-embedding-3-large-2024-02-01"

    @model_validator(mode="after")
    def _validate_outbox_invariants(self) -> Self:
        _validate_non_empty_url(self.database_outbox_url, "DATABASE_OUTBOX_URL", ("postgresql",))
        _validate_postgres_role(
            self.database_outbox_url,
            field_name="DATABASE_OUTBOX_URL",
            environment=self.environment,
            allowed_roles=_OUTBOX_ALLOWED_ROLES,
            forbidden_roles=_OUTBOX_FORBIDDEN_ROLES,
        )
        _validate_postgres_password(
            self.database_outbox_url,
            field_name="DATABASE_OUTBOX_URL",
            environment=self.environment,
        )
        _validate_non_dev_secret(
            self.neo4j_password,
            field_name="NEO4J_PASSWORD",
            environment=self.environment,
        )
        _validate_non_empty_url(self.redis_url, "REDIS_URL", ("redis://", "rediss://"))
        _validate_non_empty_url(self.redis_auth_url, "REDIS_AUTH_URL", ("redis://", "rediss://"))
        _validate_non_empty_url(
            self.celery_broker_url, "CELERY_BROKER_URL", ("redis://", "rediss://")
        )
        _validate_non_empty_url(
            self.celery_result_backend, "CELERY_RESULT_BACKEND", ("redis://", "rediss://")
        )
        _validate_split_redis(self.redis_url, self.redis_auth_url)
        _validate_split_redis(
            self.celery_broker_url,
            self.redis_auth_url,
            ephemeral_field_name="CELERY_BROKER_URL",
        )
        _validate_split_redis(
            self.celery_result_backend,
            self.redis_auth_url,
            ephemeral_field_name="CELERY_RESULT_BACKEND",
        )
        _validate_non_dev_s3_kms(
            environment=self.environment,
            kms_provider=self.kms_provider,
            s3_access_key=self.s3_access_key,
            s3_secret_key=self.s3_secret_key,
            audit_kms_key_id=self.audit_kms_key_id,
        )
        _validate_non_dev_llm(
            environment=self.environment,
            llm_api_key=self.llm_api_key,
            embedding_api_key=self.embedding_api_key,
        )
        _validate_non_dev_email(
            environment=self.environment,
            email_provider=self.email_provider,
            smtp_use_tls=self.smtp_use_tls,
            smtp_user=self.smtp_user,
            smtp_password=self.smtp_password,
            email_webhook_url=self.email_webhook_url,
            email_webhook_secret=self.email_webhook_secret,
        )
        for field_name in ("llm_model_fast", "llm_model_synth", "embedding_model"):
            setattr(
                self,
                field_name,
                validate_model_pin(
                    getattr(self, field_name),
                    role=field_name.upper(),
                    environment=self.environment,
                ),
            )
        return self


class MlInferenceSettings(_BaseAegisSettings):
    """Configuration for `rag-ml-inference` (stateless internal synchronous ML tier, ADR-0013).

    Zero database, S3, Redis, or external LLM credentials; hosts pinned Presidio NER,
    `bge-reranker-v2-m3`, and DeBERTa NLI weights only.
    """

    ml_inference_port: int = Field(default=8001, ge=1, le=65535)
    ml_inference_timeout_seconds: int = Field(default=5, ge=1, le=60)

    nli_model: str = "local:deberta-v3-large-mnli-fever-anli@sha256:REPLACE_WITH_DIGEST"
    reranker_model: str = "local:bge-reranker-v2-m3@sha256:REPLACE_WITH_DIGEST"
    presidio_spacy_model: str = "local:en_core_web_lg-3.8.0@sha256:REPLACE_WITH_DIGEST"

    @model_validator(mode="after")
    def _validate_ml_pins(self) -> Self:
        for field_name in ("nli_model", "reranker_model", "presidio_spacy_model"):
            setattr(
                self,
                field_name,
                validate_model_pin(
                    getattr(self, field_name),
                    role=field_name.upper(),
                    environment=self.environment,
                ),
            )
        return self


class AdminCliSettings(_BaseAegisSettings, _S3KmsMixin, _EmailMixin):
    """Configuration for out-of-band `aegis-admin` operator CLI (ADR-0012 / ADR-0013).

    Role-scoped to `DATABASE_ADMIN_URL` (`aegis_admin`) and `REDIS_AUTH_URL`.
    Never deployed to `rag-api` or worker pods.
    """

    api_public_base_url: str = "http://localhost:8000"
    frontend_app_url: str = "http://localhost:5173"

    database_admin_url: str = "postgresql+asyncpg://aegis_admin:change-me@localhost:5432/aegis"
    database_pool_size: int = Field(default=10, ge=1, le=50)
    database_statement_timeout_ms: int = Field(default=5000, ge=100, le=60000)

    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "aegis"
    neo4j_password: SecretStr = SecretStr("change-me")

    redis_auth_url: str = "redis://localhost:6380/0"
    embedding_dimensions: int = Field(default=1024, ge=64, le=4096)
    audit_kms_key_id: str = ""

    bootstrap_invite_ttl_seconds: int = Field(default=86400, ge=300)
    break_glass_session_ttl_seconds: int = Field(default=3600, ge=300, le=3600)
    dev_seed_admin_enabled: bool = False

    @model_validator(mode="after")
    def _validate_admin_cli_invariants(self) -> Self:
        _validate_non_empty_url(self.database_admin_url, "DATABASE_ADMIN_URL", ("postgresql",))
        _validate_postgres_role(
            self.database_admin_url,
            field_name="DATABASE_ADMIN_URL",
            environment=self.environment,
            allowed_roles=_ADMIN_CLI_ALLOWED_ROLES,
            forbidden_roles=_ADMIN_CLI_FORBIDDEN_ROLES,
        )
        _validate_postgres_password(
            self.database_admin_url,
            field_name="DATABASE_ADMIN_URL",
            environment=self.environment,
        )
        _validate_non_dev_secret(
            self.neo4j_password,
            field_name="NEO4J_PASSWORD",
            environment=self.environment,
        )
        _validate_non_empty_url(self.redis_auth_url, "REDIS_AUTH_URL", ("redis://", "rediss://"))
        _validate_dev_seed_admin(
            dev_seed_admin_enabled=self.dev_seed_admin_enabled,
            environment=self.environment,
        )
        _validate_non_dev_s3_kms(
            environment=self.environment,
            kms_provider=self.kms_provider,
            s3_access_key=self.s3_access_key,
            s3_secret_key=self.s3_secret_key,
            audit_kms_key_id=self.audit_kms_key_id,
        )
        _validate_non_dev_email(
            environment=self.environment,
            email_provider=self.email_provider,
            smtp_use_tls=self.smtp_use_tls,
            smtp_user=self.smtp_user,
            smtp_password=self.smtp_password,
            email_webhook_url=self.email_webhook_url,
            email_webhook_secret=self.email_webhook_secret,
        )
        return self
