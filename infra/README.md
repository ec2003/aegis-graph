# Infrastructure & Kubernetes Baseline (`infra/`)

Single-cluster Kubernetes baseline manifests for AegisGraph v1, implementing the compute sizing, workload isolation, and egress allowlists owned by [docs/SyRS.md](../docs/SyRS.md) §2.1–2.2, [ADR-0006](../docs/adr/0006-deployment-baseline.md), [ADR-0013](../docs/adr/0013-synchronous-ml-inference-and-auth-redis-topology.md), and [SECURITY.md](../SECURITY.md).

## Layout

```plaintext
infra/
├── README.md
└── k8s/
    └── base/
        ├── kustomization.yaml      # Kustomize base entrypoint
        ├── namespace.yaml          # Restricted Pod Security Standards namespace
        ├── rag-api.yaml            # Stateless FastAPI + SSE Deployment & Service (zero ML weights)
        ├── rag-ml-inference.yaml   # Stateless ML RPC Deployment & Service (NER, reranker, NLI)
        ├── rag-worker-ingest.yaml  # Dockerfile.worker Deployment (queue_heavy, aegis_app only)
        ├── rag-worker-outbox.yaml  # Dockerfile.worker Deployment (queue_fast, aegis_outbox_relay)
        ├── quarantine-clamav.yaml  # Isolated standalone ClamAV scanner Deployment & Service
        └── network-policies.yaml   # Default-deny + per-service ingress/egress NetworkPolicies
```

## Security & Blast-Radius Guarantees

- **Non-root & read-only rootfs:** Every application pod runs with `runAsNonRoot: true`, `readOnlyRootFilesystem: true`, `allowPrivilegeEscalation: false`, `capabilities.drop: ["ALL"]`, and `seccompProfile.type: RuntimeDefault`.
- **Standalone `quarantine-clamav`:** Accepts ingress _only_ from `rag-worker-ingest` on TCP `3310`, allows outbound egress _only_ to cluster DNS and public `freshclam` mirrors (RFC 1918, loopback, and link-local CIDRs explicitly denied), and mounts zero database, S3/MinIO, Redis, KMS, or LLM secrets.
- **Zero external egress on `rag-ml-inference`:** Accepts ingress _only_ from `rag-api` and `rag-worker-ingest` on TCP `8001` with outbound egress restricted strictly to cluster DNS and internal OTLP collection.
- **Split worker workloads (`Dockerfile.worker`):**
  - `rag-worker-ingest` runs `queue_heavy` with `aegis-worker-ingest-secrets` (`DATABASE_URL`, `REDIS_URL`, S3/KMS, LLM) and is blocked at the `NetworkPolicy` layer from `redis-auth`, `neo4j`, and `smtp-relay`.
  - `rag-worker-outbox` runs `queue_fast` with `aegis-worker-outbox-secrets` (`DATABASE_OUTBOX_URL`, `REDIS_AUTH_URL`, Neo4j, S3/KMS, SMTP) and is blocked from `quarantine-clamav` and `rag-ml-inference`.

## Usage

Render the base manifests with Kustomize (environment overlays for Dev, Staging, and Production inject environment-specific `ConfigMap`s, external secret bindings, image digests, and HPA rules):

```bash
kubectl kustomize infra/k8s/base
```

> **Secrets policy:** Never commit real Kubernetes `Secret` manifests or credentials to this directory. Environment overlays bind secrets from the cluster secret manager (e.g., External Secrets Operator / Cloud KMS) matching the role-scoped variables in [.env.example](../.env.example).
