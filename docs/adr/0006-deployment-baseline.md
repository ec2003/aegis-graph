# 0006. Deployment baseline: Compose for development, single-cluster Kubernetes for production v1

- **Status:** Accepted (amended by [ADR-0013](0013-synchronous-ml-inference-and-auth-redis-topology.md) and [ADR-0014](0014-frontend-spa-architecture.md) — adds `rag-ml-inference`, split `REDIS_AUTH_URL`, ClamAV, dev Mailpit stub, and `web-spa` static hosting)
- **Date:** 2026-12-07
- **Deciders:** Platform Engineering, SRE
- **Affects:** [SyRS.md](../SyRS.md) §2.1–2.2, [OPERATIONS.md](../OPERATIONS.md), [WBS.md](../WBS.md) 1.2.3

## Context

[AegisGraph.md](../AegisGraph.md) left the deployment target open between a self-hosted
Docker Compose / single-cluster Kubernetes setup for a small team and a multi-tenant cloud SaaS.
[SyRS.md](../SyRS.md) §2.1 already describes a sized cluster (replicas, HPA, heap/pagecache
splits), which only makes sense on Kubernetes, so the baseline was internally inconsistent
with its own question.

## Decision

1. **Development and CI:** Docker Compose brings up Postgres, Neo4j, Redis (cache + auth state), MinIO, ClamAV, `rag-ml-inference`, Mailpit (dev email stub), and Langfuse with one command. This is the only supported local topology.
2. **Production v1:** a **single Kubernetes cluster**, one namespace per environment, with the
   sizing in [SyRS.md](../SyRS.md) §2.1 as the resource-request baseline. `rag-api` and
   `rag-ml-inference` are stateless and HPA-scaled; `web-spa` is served as immutable static
   assets behind Ingress/CDN; the single `Dockerfile.worker` image is deployed as isolated
   workloads (`rag-worker-ingest` for parsing/embedding with `DATABASE_URL` only, and
   `rag-worker-outbox` for outbox/reconciler/DSAR/ACL sweeps with `DATABASE_OUTBOX_URL` and
   `REDIS_AUTH_URL`) alongside a standalone `quarantine-clamav` deployment with strict
   NetworkPolicies and per-tenant concurrency caps.
3. **Scale target for v1 is bounded and stated:** up to **50 tenants**, **50 concurrent
   interactive sessions**, and **10,000 documents/tenant** at a 20–50 file batch cadence. Beyond
   that is a v2 capacity exercise, not a silent assumption.
4. **Multi-tenant cloud SaaS control plane (signup, metered billing, per-region sharding) is
   explicitly out of scope for v1.** Tenants are provisioned by an operator action.
5. **Infrastructure is reproducible:** all cluster resources come from Infrastructure as Code,
   reviewed in PRs. No console-click changes in production.

## Consequences

- **Easier:** one deployment story for all engineers; the sizing table becomes actionable;
  single-cluster operation is a well-trodden path for a small team.
- **Harder:** no cross-region failover at v1 — the DR targets in
  [SyRS.md](../SyRS.md) §2.4 are single-cluster, restore-based, and must be read that way.
- **Forbidden:** assuming unbounded concurrency; deploying any service without resource
  requests/limits; stateful services outside the managed data tier.
- **Verified by:** [OPERATIONS.md](../OPERATIONS.md) contains the capacity-review trigger
  thresholds; WBS 6.2.1 covers canary rollout on this cluster.

## Alternatives considered

- **Cloud SaaS (multi-region, metered) at v1.** Rejected: it multiplies compliance surface
  ([ADR-0007](0007-compliance-baseline.md)) before the product has a validated query mix.
- **Compose in production.** Rejected for v1 production: no rolling upgrade, no HPA, no
  meaningful health-gated rollout. Acceptable only for a single-tenant pilot deployment.
- **Serverless/managed per-component.** Deferred: the GPU-affine worker tier and the
  long-lived SSE connections fit a cluster better than a function runtime.
