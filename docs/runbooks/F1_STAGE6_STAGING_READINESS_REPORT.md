# F1 Stage 6 — Staging Readiness Report

> Readiness/preflight only. **No Staging or production action was taken.** Feature Flag OFF; D4 not performed; no merge/PR; Frozen v4.1 and Amendment 001 untouched.

## 1. Evidence on the reference revision `32f2508142f85c2ea968c109963c3c785104f3bd`
| Evidence | Result |
|---|---|
| PG16 full installer suite (`unittest discover`, synthetic schema, local) | 303 tests, OK, 24 skipped (all skips are real-schema/Django-only tests that need the PG18 CI job) |
| PG18 CI run 46125673543 (commit 1e412c2, adds the census tests) | `synthetic-schema` 288 OK/2 skipped; `real-migrated-database` 247 OK/15 skipped; `django-tests` 14 + 2 OK, 0 skipped |
| PG18 CI run 46121050885 (reference commit 32f2508) | `synthetic-schema` 281 OK/2 skipped; `real-migrated-database` 240 OK/15 skipped; `django-tests` 14 + 2 OK, 0 skipped |
| Privilege census (new, read-only) | Passes on a clean v4 install; see `F1_STAGE6_PRIVILEGE_CENSUS_SAMPLE_OUTPUT.txt`; negative tests prove it fails on injected drift |

## 2. Documents produced in Stage 6
* `docs/runbooks/F1_STAGE6_STAGING_READINESS_CHECKLIST.md` — preconditions, exact order, approvals, acceptance.
* `docs/runbooks/F1_STAGE6_ROLLBACK_AND_RECOVERY.md` — reversibility matrix, R-1..R-4, limits.
* `docs/runbooks/F1_STAGE6_SECRETS_AND_CONFIGURATION.md` — secret/key/config inventory, key ceremony, handling rules.
* `docs/runbooks/F1_STAGE6_STAGING_PROOF_PLAN.md` — proofs S-1..S-12 and immediate-stop criteria.
* `ops/catalog_security_installer/staging/privilege_census.sql` + `tests/test_stage6_census.py` — read-only census and its tests.
* This report; the Installer README gained the missing v4 section.

## 3. Security review findings (new in Stage 6)
* **Historical F-1 (B3, pre-v5):** the original census identified PUBLIC-derived pgsodium access. This finding is superseded by Installer v5 F-A: the v5 manifest now enforces and verifies PUBLIC denial and the verifier's exact `crypto_sign_verify_detached` grant. The v5 contract is functionally verified on PG18 synthetic and real Django-migrated schemas. Real-provider/Staging verification remains part of B2. The old manual hardening rehearsal script is superseded and must not be applied.
* Everything else in the census holds: NOLOGIN owners, ownership of key/ledger tables by their dedicated roles, pinned `search_path` on every SECURITY DEFINER function, no PUBLIC EXECUTE, Runtime EXECUTE on `consume_signed_command` only, no Verifier DML on key/ledger tables.

## 4. Staging blockers (single maintained list)
| ID | Blocker / open item | Blocks | Needed to clear |
|---|---|---|---|
| B1 | Historical full-suite evidence on 32f2508 does not cover the current candidate commit. | Staging start | Run the required full suite on the exact final deployable commit and record the CI run ID. |
| B2 | Read-only preflight mechanism is tested; real provider support for pgsodium preload, `pgsodium.enable_event_trigger=off`, package/version and provider-side key/getkey mechanism is unknown. PostGIS availability is also unproven. | Staging start | Written provider/DBA confirmation; run `server_preflight.sql`; after separately approved provisioning verify installed extension versions, Installer v5 and strict census. See `F1_STAGE8_B2_B10_B11_PLATFORM_PREFLIGHT.md`. |
| B3 | Installer v5 pgsodium hardening contract and strict census functionally verified on PG18 synthetic and real Django-migrated schemas. Real Staging provider validation remains B2. | Staging/Production assurance | B2 provider compatibility plus v5 verification/census on the authorized target; no use of superseded hardening SQL. |
| B4 | Versioned, idempotent `staging/provision_runtime_v1.sql` exists and is wired into real-schema Django E2E; real target execution remains unproven. | Staging step 10 | Execute only after explicit approval; verify exact seven SELECT grants/no DML and rerun strict census. |
| B5 | Owner-approved architecture baseline: dedicated signer identity, Secret Manager, two operators plus observer, append-only audit and one-way compromise revocation. Implementation/provider and rehearsal remain open. | Staging key rehearsal / Production readiness | Select provider; implement signer isolation and protected seed retrieval; prove Web Workers/Runtime cannot read seed; rehearse with disposable Staging key. |
| B6 | **Policy baseline recorded; capacity evidence open.** D-F1-7 remains in force: no automatic cleanup of command ledger, nonce ledger or outcomes; key_audit_log is append-only with no automatic deletion. Archive/partitioning is not authorized in Phase 1. | Production readiness / capacity sign-off | Complete measured real-schema baseline, sustained/burst growth forecast, DBA/platform capacity confirmation, separate backup/PITR policy and B9 restore evidence. See `F1_STAGE6_B6_RETENTION_AND_CAPACITY_POLICY.md`. |
| B7 | **Proposal drafted; operational closure open.** SQLSTATE semantics, signal catalogue, severity model, telemetry redaction, least-privilege observer boundary and acceptance evidence documented. | Operational acceptance / before Flag ON | Owner approval; named owners/provider; measured thresholds; Secret Manager audit integration; alert/noise tests; log-leakage review; read-only observer proof and incident drills. See F1_STAGE8_B7_MONITORING_AND_ALERTING.md. |
| B8 | Owner-approved stable `command_id` contract; real Django form caller, durable retry state and real-schema E2E wiring are not implemented/proven. | Flag ON | Implement approved caller contract and prove ID survives timeout/lost response/refresh; same-ID replay and different-request rejection. |
| B9 | Disposable restore/revocation mechanism tests pass, but no Staging-like rehearsal exists. A restore can roll back post-marker key revocation; no independent revocation reconciliation contract is approved/proven. | Staging acceptance / key security | Approve an independent durable revocation source/reconciliation contract; rehearse pre-install and installed-state restore on a disposable target; prove post-marker revoked keys remain rejected, then archive full evidence. See `F1_STAGE8_B9_RESTORE_REVOCATION_REHEARSAL.md`. |
| B10 | No real application/signer/DB host skew or NTP evidence recorded. | Staging start | Run clock checker from every app and dedicated signer host; require median skew <1 s plus independent positive NTP/provider evidence. |
| B11 | CI baseline is PG18 + pgsodium 3.1.11 + PostGIS 3.6.x; actual Staging major/minor and exact extension versions are unknown. | Staging start | Record full version tuple; if PostgreSQL major differs from PG18, run same-major real-schema tests on the candidate commit. PG >=16 alone is insufficient. |
| B12 | D4 (Runtime INSERT revocation) is a separate final gate and is not done | Production enablement | Own gate with rollback plan |
| B13 | The Django `django-tests` job lives only in this branch's workflow; nothing was merged | Integration | Merge decision (not taken) |

## 5. Remaining actions before Staging can start
1. Obtain provider/DBA confirmation and close B2 with the read-only preflight plus post-provisioning Installer v5 verification/census.
2. Close B10 with per-host clock skew and NTP evidence; close B11 with exact version tuple and same-major real-schema tests if the major differs from PG18.
3. Re-run the required full suite on the exact deployable commit (B1); close B4 operational verification and rehearse B9 on a restored copy.
4. Implement the approved B5/B8 contracts and collect their acceptance evidence before any Flag ON decision.
5. Obtain explicit written approval for each **[APPROVAL]** step in the checklist.
Staging remains **not started**; the Feature Flag is OFF and D4 is untouched.

## 6. Historical addendum — architecture decisions batch (2026-11-28)
This is a point-in-time snapshot. Later Stage 7 and 2026-11-30 B5/B8 decisions in sections 7–9 supersede the older status statements below. Decisions at that time: B3 hardening approved for **rehearsal only**; B5 needed a Phase-1 review; B8 inventory was pending.
| ID | Status after this batch |
|---|---|
| B3 | **Installer v5 contract and hardening functionally verified** on PG18 synthetic and real Django-migrated schemas. The v5 manifest enforces the exact pgsodium ACL and strict census. This is not real-provider/Staging evidence; B2 remains a separate platform gate. |
| B4 | Versioned, idempotent, fail-closed `staging/provision_runtime_v1.sql` (7 SELECT grants, no DML, revokes nothing); wired into the real-schema Django e2e. |
| B5 | **Owner-approved architecture baseline (2026-11-30).** Dedicated signer identity, Secret Manager storage, two-operator-plus-observer ceremony, append-only audit and compromise revocation policy approved. Provider selection, implementation and Staging rehearsal remain open. |
| B8 | **Owner-approved stable command_id contract (2026-11-30).** Django product-management form is first caller; UUIDv4 created before first attempt and durably reused; same-ID/same-request replay and same-ID/different-request rejection. Caller wiring, durable browser retry state and real-schema E2E evidence remain open. |
| B9 | Restore drill and key-revocation drill proven on disposable copies (`test_stage6_drills.py`); **new finding F-B** (restore -> textual CHECK drift in `verify`). Real Staging drill not performed. |
| B2 | Read-only `staging/server_preflight.sql` mechanism is tested; real Staging provider support, preload, event-trigger setting, pgsodium/PostGIS package availability and installed extension verification remain unknown. **Open.** See `F1_STAGE8_B2_B10_B11_PLATFORM_PREFLIGHT.md`. |
| B10 | Read-only `staging/clock_check.py` mechanism is tested; no real application/signer/DB host skew and NTP evidence recorded. **Open.** Run on every application and dedicated signer host; require skew <1 s plus positive NTP/provider synchronization evidence. |
| B11 | CI baseline is PostgreSQL 18 + pgsodium 3.1.11 + PostGIS 3.6.x. Real Staging major/minor and exact extension versions are unknown. If the major differs from PG18, same-major real-schema validation is required. **Open.** |
| B1 | Re-run the full required suite on the exact final deployable commit; historical Stage 7 evidence is not a substitute. **Open.** |
| B6, B7, B12, B13 | unchanged, open. |
No real Staging was touched. Feature Flag OFF, D4 not executed, no Runtime INSERT revocation, Frozen v4.1 / Amendment 001 unchanged.

## 7. Addendum — Stage 7 (Installer v5)
Installer v5 is **FUNCTIONALLY VERIFIED / ACCEPTANCE READY** on PostgreSQL 18 and the real Django-migrated schema. Synthetic suite: 349 tests, 2 skipped, zero failures. Real migrated schema suite: 299 tests, 16 skipped, zero failures. Targeted Django tests 14/14 and real-schema adapter 2/2 passed locally. See `docs/design/F1_STAGE7_INSTALLER_V5_CONTRACT.md` and `docs/runbooks/F1_STAGE7_FINAL_VERIFICATION_ADDENDUM.md`. This closes the prior CI evidence gap for the v5 contract; it does not prove a managed Staging provider or authorize Staging. The Stage 6 pgsodium hardening SQL is superseded; the v5 census is strict automatically. Owner decisions O-7.1/O-7.2 remain the v5 pgsodium scope/function-identity contract.


## 8. Addendum — B7 monitoring and alerting proposal (2026-11-30)

B7 is no longer an undefined item: the architecture proposal and runbook have been drafted. The Stage 5 error taxonomy was checked against catalog/services/signed_product_create.py and docs/design/F1_STAGE5_SIGNED_COMMAND_EXECUTION_CONTRACT.md. In particular, 23505 means command digest conflict or nonce reuse, not ordinary exact replay; PM001 is a scope-claim mismatch.

The proposal defines signal groups, severity classes, data-minimization rules, least-privilege monitoring, incident playbooks and acceptance evidence. It deliberately sets no numeric thresholds, SLOs, providers or paging owners without measurements and owner/platform confirmation.

**B7 remains open** pending owner approval, provider/owner selection, measured thresholds, Secret Manager audit integration, alert delivery/noise tests, log-leakage review, read-only observer proof and operational drills. No code, SQL, grants, keys, Staging/Production or Feature Flag changes were made. Feature Flag OFF; D4 not executed.


## 9. Addendum — B9 restore/revocation security review (2026-11-30)

**Status: OPEN — disposable mechanism tests pass; recovery-safe revocation reconciliation is not designed or proven.**

The B9 review separates pre-install recovery (the expected Installer state is “not installed”) from installed-state recovery (Installer v5 verification must exit 0, allowing only its exact five documented CHECK-expression forms). The old wording conflated these two recovery targets and has been clarified in the rollback runbook.

A further security dependency is now explicit: restoring a database marker older than a key revocation can restore that key's previous ACTIVE status and roll back the corresponding key audit rows. Removing the private seed from Secret Manager prevents new signatures but does not by itself prove that a previously signed, unconsumed command will be rejected against a restored ACTIVE public key.

No independent durable revocation source or reconciliation procedure is currently approved. B9 therefore remains OPEN until that contract is selected and a disposable restore test proves post-marker revocation remains effective. The updated protocol is `F1_STAGE8_B9_RESTORE_REVOCATION_REHEARSAL.md`.

PostgreSQL's official documentation confirms that `pg_dump` exports one database and does not include cluster-global roles/tablespaces; `pg_dumpall` is the separate utility for global objects. Target role reconciliation must therefore be explicit and provider/DBA-controlled, not inferred from a successful database restore.

No Staging/Production restore, key operation, role/grant change, SQL, migration, D4 or Feature Flag change was performed. Feature Flag remains OFF.


## 10. Addendum — B9 independent revocation authority proposal (2026-11-30)

DM-108 records a provider-neutral candidate architecture: independent append-only revocation journal, authority-signed snapshots, event-first revocation ordering and an external restore gate. Option A is recommended for Phase 1 but is **not owner-approved or implemented**. The online per-command authority check and replicated-database alternatives are documented with their trade-offs.

B9 remains OPEN. Owner approval is required for the candidate, provider selection, trust bootstrap/authority-key custody, recovery-gate enforcement and durability requirements. No provider or implementation has been selected. No code, SQL, migration, key, role/grant, Staging/Production, D4 or Feature Flag action was performed. Feature Flag remains OFF.
