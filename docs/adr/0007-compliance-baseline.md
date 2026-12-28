# 0007. Compliance baseline: GDPR and SOC 2 at v1, HIPAA and air-gap as tenant profiles

- **Status:** Accepted (amended by [ADR-0009](0009-citation-locking-and-erasure-lifecycle.md) and [ADR-0013](0013-synchronous-ml-inference-and-auth-redis-topology.md) — single-document erasure uses in-place tombstoning + ref-counted vault/cache purge; WORM audit uses a dedicated platform KMS key)
- **Date:** 2026-12-07
- **Deciders:** Security, Legal, Platform Engineering
- **Affects:** [SRS.md](../SRS.md) NFR-06, [DATA-PRIVACY.md](../DATA-PRIVACY.md), [THREAT-MODEL.md](../THREAT-MODEL.md), [SECURITY.md](../../SECURITY.md)

## Context

[AegisGraph.md](../AegisGraph.md) asked which compliance regimes must be reflected in the
specification (SOC 2, GDPR, HIPAA, on-prem air-gapped), and
[SRS.md](../SRS.md) NFR-06 asserted "compliance and erasure" without naming a regime. A
compliance claim with no named regime is unauditable, and HIPAA/air-gap materially change the
architecture (BAA-scoped subprocessors, no external LLM egress at all).

## Decision

1. **v1 baseline targets: GDPR (as a data processor) and SOC 2 Type II readiness.**
   These drive [DATA-PRIVACY.md](../DATA-PRIVACY.md): lawful-basis record, retention
   schedule, DSAR procedure, crypto-shredding, immutable audit log, and access review.
2. **HIPAA is a tenant profile, not a global property.** A HIPAA tenant requires: BAA with
   every subprocessor, per-tenant KMS key, ZDR enforced on all providers, and PII vault
   mandatory rather than optional.
3. **Air-gapped / on-prem is a deployment profile.** It requires self-hosted weights for all
   six model roles ([ADR-0005](0005-model-pinning-and-provider-policy.md)), a self-hosted
   gateway, and no external package fetches at runtime. The architecture already permits this
   because every outbound call goes through the gateway interface.
4. **Every compliance claim must name its control and its evidence.** A statement like
   "immutable audit" is only admissible with the enforcing artifact (append-only trigger,
   revoked UPDATE/DELETE grant, or WORM bucket) named next to it.

## Consequences

- **Easier:** tenant-wide erasure is cryptographic per tenant (row deletion plus tenant KMS key destruction), while single-document erasure uses in-place tombstoning plus reference-counted vault/cache purge ([ADR-0009](0009-citation-locking-and-erasure-lifecycle.md), [ADR-0013](0013-synchronous-ml-inference-and-auth-redis-topology.md)).
- **Harder:** HIPAA tenants cannot use a provider without a BAA, which constrains
  [ADR-0005](0005-model-pinning-and-provider-policy.md) at deploy time.
- **Forbidden:** claiming HIPAA or air-gap support for a tenant that has not been provisioned
  with the corresponding profile.
- **Verified by:** access review cadence and audit-log immutability test in
  [OPERATIONS.md](../OPERATIONS.md); DSAR drill in [DATA-PRIVACY.md](../DATA-PRIVACY.md).

## Alternatives considered

- **Claim all four regimes at v1.** Rejected: unauditable, and HIPAA/air-gap would stall the
  baseline design on procurement questions that do not affect the core architecture.
- **No named regime.** Rejected: NFR-06 becomes untestable.
