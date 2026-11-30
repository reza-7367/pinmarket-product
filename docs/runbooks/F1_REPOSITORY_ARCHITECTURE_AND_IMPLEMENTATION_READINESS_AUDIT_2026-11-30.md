# F1 — Repository Architecture and Implementation Readiness Audit

**Audit date:** 2026-11-30  
**Repository:** `reza-7367/pinmarket-product`  
**Branch:** `feature/f1-provisioning-installer`  
**Audited branch HEAD:** `b821c33a71f1562acad1b53fafd652930a6bba02`  
**Latest successful code-verification commit:** `3893ae56e70d3b33de79ca3e76d6269010bf9ad1`  
**Scope:** Static repository/tree, selected implementation paths, architecture contracts, runbooks and GitHub Actions evidence. This is not a live Staging/Production audit and does not execute code, SQL, migrations, provisioning or recovery operations.

## 1. Executive result

The repository has a substantial, tested F1 foundation: PostgreSQL Installer v5, the signed-command database boundary, key registry and command/nonce/outcome ledgers, Django adapter probes, privilege-verification scripts and PostgreSQL 18 CI workflows.

The latest inspected F1 workflow run is successful:
- Workflow run: [46354693217](https://github.com/reza-7367/pinmarket-product/actions/runs/46354693217)
- Tested commit: `3893ae56e70d3b33de79ca3e76d6269010bf9ad1`
- All three jobs completed successfully: real Django-migrated schema Installer, synthetic Installer suite, and Django/PostgreSQL adapter tests.
- Current branch HEAD is `b821c33a71f1562acad1b53fafd652930a6bba02`. GitHub comparison confirms the commits after the tested code commit change documentation only; no application code, migrations or Installer files changed in that interval. Thus the current branch code corresponds to the latest successful workflow-tested code, while the current HEAD itself is a later documentation-only descendant.

This successful CI result validates the tested Installer and adapter scope only. It does **not** prove B5 signer isolation, B8 real caller retry lifecycle, B9 independent authority implementation, real Staging qualification, B6 capacity, B7 operational monitoring or rollout readiness.

**Overall disposition: F1 Installer v5 foundation = FUNCTIONALLY VERIFIED / ACCEPTANCE READY; broader signed Product-create operational readiness = NOT READY; B9 = OPEN; Feature Flag = OFF.**

## 2. Findings requiring action

### F1-AUD-01 — B5 signer isolation is not implemented in the inspected application code
**Severity: HIGH — blocks signed-path readiness.**

Evidence:
- `catalog/security/signing.py` loads `CATALOG_SIGNING_PRIVATE_KEY_HEX` from Django settings and constructs the Ed25519 signing key in the application process.
- `FreshMarket/settings.py` sources that setting from the process environment.
- This is inconsistent with the approved B5 target: a dedicated non-human signer identity/process, separate from Django Web Workers and Runtime DB identity, with Secret Manager protected file/mount or in-memory retrieval and no seed in Web Worker processes or environment variables.

Required next work:
1. Define the signer request/response contract and authenticated local or service boundary.
2. Move private-key retrieval and signing into the dedicated isolated signer component.
3. Prove Web Workers and Runtime cannot read the seed or invoke unauthorized key administration.
4. Add log/core-dump/secret-scrubbing and negative identity tests.
5. Keep only synthetic test keys in CI.

No key or secret operation was performed during this audit.

### F1-AUD-02 — B8 has a service-level command_id foundation but no proven production caller
**Severity: HIGH — blocks signed form acceptance.**

Evidence:
- `catalog/services/signed_product_create.py` accepts a caller-supplied `command_id`, derives nonce and correlation identity from it, but also generates a new UUID when the argument is omitted.
- The approved B8 caller inventory states the first production caller is the Django product-management form, but that form/view integration and durable retry state are not yet implemented/proven.
- The inspected user-facing view paths do not provide evidence of a production call through this signed service.

Required next work:
1. Locate/implement the actual Product-management form and view integration.
2. Generate UUIDv4 before the first attempt and persist it in a reviewed server-side intent/session-backed retry mechanism.
3. Require explicit caller-supplied ID on the signed path; do not silently mint a new ID on retry.
4. Prove lost response, refresh, same-ID retry, changed-payload rejection, permission revocation and concurrent duplicates against the real Django-migrated schema and Runtime identity.

The existing service/ledger tests are not substitutes for the real user-facing retry lifecycle.

### F1-AUD-03 — B9 is architecture/documentation, not an implemented independent authority
**Severity: CRITICAL — B9 remains OPEN.**

Evidence:
- The repository contains approved DM-108…DM-116 contracts and runbooks.
- The inspected application tree does not contain an implemented independent revocation journal service, monotonic checkpoint Registry, two independent Witness services, external Recovery Gate or Root/ERA trust-control runtime.
- The current Product key registry and `key_audit_log` are local database mechanisms; they do not by themselves meet the independent post-restore authority requirement.

Required next work:
1. Complete implementation-level formats/state machines/threat model and dependency review.
2. Separately authorize provider/failure-domain qualification before selecting or provisioning infrastructure.
3. Implement the authority, trust, Registry, 2-of-2 Witness protocol and external gate in the DM-116 dependency order.
4. Execute the full isolated negative/concurrency/common-mode and restore/revocation acceptance suite.
5. Do not mark B9 closed until all DM-116 exit criteria are evidenced.

### F1-AUD-04 — B6 capacity evidence is not yet measured
**Severity: HIGH — operational readiness gate.**

The retention policy is approved and prohibits automatic deletion of Ledger, Nonce, Outcome and key audit records. The required real-schema growth, index/WAL, backup/PITR, restore-duration and free-capacity measurements/forecast are not recorded as completed evidence. No TTL, row cap or deletion schedule may be invented to compensate.

### F1-AUD-05 — B7 monitoring remains a proposal/open operational gate
**Severity: HIGH — operational readiness gate.**

The monitoring runbook explicitly leaves provider integration, named owners/on-call, measured thresholds, dashboards, alert delivery/acknowledgement tests, secret-access audit integration and redaction review open. It must remain read-only and must not expand Runtime DB privileges.

### F1-AUD-06 — B2/B10/B11 are not proven on real Staging
**Severity: HIGH — environment qualification gate.**

Read-only preflight and clock-check mechanisms exist and are tested, and the CI PostgreSQL 18 tuple is known. Real provider/DBA confirmation, exact Staging PostgreSQL/pgsodium/PostGIS tuple, preload/configuration evidence, application/signer host clock and independent NTP evidence are absent. The documented <1-second median skew condition and other preflight gates remain binding.

## 3. Documentation drift and reconciliation

1. `CATALOG_IMPLEMENTATION_STATUS.md` still identifies the branch as `architecture/reconciliation-v3.2` and says last updated 2026-11-22, although this active branch is `feature/f1-provisioning-installer` and later F1 decisions are recorded through DM-116. Its header must be refreshed.
2. `F1_STAGE7_VERIFICATION_RESULTS.md` is a historical pre-final report: it records PG16 synthetic results and says final PG18/real-schema acceptance is still pending. It is superseded by `F1_STAGE7_FINAL_VERIFICATION_ADDENDUM.md` and the later successful PG18 workflow run 46354693217. The historical report must be labelled accordingly, not deleted.
3. The DM-108 contract's snapshot section still says the DM-109 trust proposal is not owner-approved. This is stale: DM-109 has a binding approved contract, refined by DM-114. The contract must point to the binding contract and retain the proposal only as historical design material.
4. The B5 and B8 runbooks correctly state that operational integration remains open; this audit adds exact source-level evidence so the gaps are actionable rather than merely generic.
5. Earlier status sections in the long implementation history are chronological records. Later approved decisions and this audit supersede conflicting historical status text; do not interpret old pending labels as the current state.

## 4. Verified foundations — what is already real

- Installer v5 implementation, manifest, SQL object definitions and read-only verification path exist.
- PostgreSQL Installer tests include synthetic and real-schema coverage.
- PostgreSQL 18 CI run 46354693217 passed all three jobs, including the real Django-migrated schema job and the Django adapter job under the Runtime identity.
- The project signer vs independent Ed25519 signer check is part of the successful workflow.
- Signed Product-create PostgreSQL function boundary, key registry, command ledger, nonce ledger, outcomes and associated tests exist.
- Read-only platform preflight and clock-check scripts exist.
- Approved B5/B6/B8 and B9 architecture/runbook documents exist.

These foundations should be preserved. The next implementation batch must not rewrite or weaken the Installer v5 boundary.

## 5. Recommended next work package

The first implementation package should be **F1-P1: B5/B8 Signed-Create Entry and Signer Boundary**, after separate explicit implementation authorization.

Suggested internal order:
1. Map the current Product-management form/view and confirm the actual domain Product-create entry point.
2. Specify the dedicated signer interface, process identity and secret retrieval contract.
3. Implement stable caller-owned command_id and durable retry intent.
4. Add real Django form/view end-to-end tests under the real Runtime DB identity.
5. Add signer isolation, secret leakage and authorization-revocation negative tests.
6. Run targeted tests, focused regression, then full regression on the exact commit; preserve CI evidence.

B9 authority implementation is a separate larger work package and must follow the DM-116 prerequisite order. Do not begin provider provisioning or production-like recovery based only on documentation approval.

## 6. Explicit authorization and safety boundary

This audit is read-only. It did not change application code, schema, SQL, migrations, roles/grants, secrets, keys, provider settings, Staging/Production, restore state, D4 or Feature Flag.

`CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0` remains mandatory. B9 remains OPEN. The audit does not authorize implementation or operational actions; obtain separate explicit authorization before beginning F1-P1 or any infrastructure/security operation.
