<!-- PR title must follow Conventional Commits: <type>(<scope>): <imperative summary> -->

## What and why

<!-- Link the requirement, work-package, or ADR ID (e.g., Refs: FR-05, WBS 3.2.2, ADR-0012). -->

## Blast radius

<!-- List documents, tables, endpoints, queues, and services touched. -->

- Documents:
- Tables / stores:
- Endpoints / queues / services:

## Verification

<!-- Paste exact commands run and observed output. Never write only "tests pass". -->

```text

```

## Documentation impact

<!-- List updated owning document(s), or write `no doc impact` with a reason. -->

## Checklist

- [ ] Owning documentation updated in this PR (or explicit `no doc impact` stated above)
- [ ] `Last reviewed` updated on modified normative docs and ADR index updated if an ADR was added/amended
- [ ] `CHANGELOG.md` updated under `Unreleased` (if user-visible or normative)
- [ ] `pwsh -File scripts/check-docs.ps1` prints `check-docs: PASS`
- [ ] No security invariant (`SECURITY.md` I-1…I-10) weakened; no secrets or PII in diff/fixtures
- [ ] Privacy-by-design check ([`docs/DATA-PRIVACY.md`](docs/DATA-PRIVACY.md) §7) satisfied for any C2/C3 change
- [ ] Change is covered by a test that fails if reverted (or gap stated plainly above)
