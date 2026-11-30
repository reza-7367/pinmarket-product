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
* **F-1 (finding B3 below).** The census showed that `pinmarket_runtime` has effective USAGE on schema `pgsodium` and EXECUTE on its functions **through PUBLIC**: the pgsodium extension itself grants them to PUBLIC. The Installer grants nothing on pgsodium. Impact: Runtime can call pgsodium's pure public functions (e.g. verification); it cannot touch the key registry, ledgers or internal functions (those assertions pass). Not hidden: the census prints a WARNING. **Proposed, not implemented:** a reviewed DBA hardening (revoke PUBLIC on the pgsodium schema, grant only to the verifier) rehearsed on a copy, because it changes an extension's default posture and could affect the extension's own roles.
* Everything else in the census holds: NOLOGIN owners, ownership of key/ledger tables by their dedicated roles, pinned `search_path` on every SECURITY DEFINER function, no PUBLIC EXECUTE, Runtime EXECUTE on `consume_signed_command` only, no Verifier DML on key/ledger tables.

## 4. Staging blockers (single maintained list)
| ID | Blocker / open item | Blocks | Needed to clear |
|---|---|---|---|
| B1 | **Cleared for 32f2508.** The project's Full Suite workflow (`catalog-postgres-tests.yml`) does not trigger on this branch automatically; a manual full-scope dispatch (run 46124417303, job `django-postgres-tests`) finished **success**. It must be repeated on the final deployable commit | Staging start | Repeat on the exact commit to be deployed |
| B2 | pgsodium availability on the Staging platform (preload + `pgsodium.enable_event_trigger=off`) is unconfirmed; the design made it conditional on managed-PostgreSQL compatibility | Staging start | DBA/provider confirmation, then checklist P0.1/P0.2 |
| B3 | pgsodium PUBLIC exposure (section 3, F-1) | Production; decision needed for Staging | Owner decision: accept with WARNING, or approve the hardening rehearsal |
| B4 | Runtime/application table-grant provisioning exists only as a devtools proof pattern, not as a versioned operations script | Staging step 10 | Approved provisioning script/runbook entry (no new privileges beyond what legacy ORM needs) |
| B5 | Key ceremony is a manual SQL procedure; the signing seed lives in the application environment (same trust zone as Runtime) | Production; security review for Staging | Security sign-off of the custody model; rotation drill |
| B6 | **Policy baseline recorded; capacity evidence open.** D-F1-7 remains in force: no automatic cleanup of command ledger, nonce ledger or outcomes; key_audit_log is append-only with no automatic deletion. Archive/partitioning is not authorized in Phase 1. | Production readiness / capacity sign-off | Complete measured real-schema baseline, sustained/burst growth forecast, DBA/platform capacity confirmation, separate backup/PITR policy and B9 restore evidence. See `F1_STAGE6_B6_RETENTION_AND_CAPACITY_POLICY.md`. |
| B7 | **Proposal drafted; operational closure open.** SQLSTATE semantics, signal catalogue, severity model, telemetry redaction, least-privilege observer boundary and acceptance evidence documented. | Operational acceptance / before Flag ON | Owner approval; named owners/provider; measured thresholds; Secret Manager audit integration; alert/noise tests; log-leakage review; read-only observer proof and incident drills. See F1_STAGE8_B7_MONITORING_AND_ALERTING.md. |
| B8 | Callers of `create_product` do not supply a stable `command_id`; end-to-end retry idempotency therefore does not exist yet for real requests (the database and adapter support it) | Flag ON (not Staging proofs) | Design decision on where `command_id` is generated/persisted per user action |
| B9 | Backup/restore (R-3) and key-revocation (R-2) drills not yet rehearsed | Staging acceptance | Execute on a restored copy |
| B10 | Clock synchronisation on DB/app hosts unverified | Staging start | P0.6 |
| B11 | Real-schema proofs run only on PG18 in CI; Staging's PostgreSQL major version may differ (Installer requires >= 16) | Staging start | Record version; rerun real-schema job on that version if different |
| B12 | D4 (Runtime INSERT revocation) is a separate final gate and is not done | Production enablement | Own gate with rollback plan |
| B13 | The Django `django-tests` job lives only in this branch's workflow; nothing was merged | Integration | Merge decision (not taken) |

## 5. Remaining actions before Staging can start
1. Owner decisions on B3, B5, B8 (design level) and approval to proceed with checklist step 2 onwards.
2. Clear B1 (green full suite), B2, B4, B10, B11.
3. Rehearse B9 on a restored copy.
4. Obtain explicit written approval for each **[APPROVAL]** step in the checklist.
Staging remains **not started**; the Feature Flag is OFF and D4 is untouched.

## 6. Addendum — architecture decisions batch (2026-11-28)
Decisions received: B3 hardening approved for **rehearsal only** (no revoke on real Staging; a WARNING alone is not acceptance); B5 needs a Phase-1 review; B8 stays a blocker (inventory first, flag OFF).
| ID | Status after this batch |
|---|---|
| B3 | **Rehearsal proven on a disposable PG16 DB** (`staging/pgsodium_hardening_v1.sql`, evidence `F1_STAGE6_B3_CENSUS_BEFORE_AFTER_HARDENING.txt`): strict census 76 violations before -> 0 after; Runtime denied pgsodium (`42501`); signed path works with no extra privilege; no hidden PUBLIC dependency. **New finding F-A:** the hardened state is flagged by Installer v4 `verify` (closed-world; sees the verifier's two pgsodium grants). Applying hardening in Staging/Production needs an Installer v5 with an exact allow-list (owner decision). Not applied to any real DB. **Open.** |
| B4 | Versioned, idempotent, fail-closed `staging/provision_runtime_v1.sql` (7 SELECT grants, no DML, revokes nothing); wired into the real-schema Django e2e. |
| B5 | `F1_STAGE6_B5_KEY_CUSTODY_SECURITY_REVIEW.md` written; needs owner sign-off and decisions O-1..O-5. **Open.** |
| B8 | `F1_STAGE6_B8_COMMAND_ID_CALLER_INVENTORY.md`: no production callers; gaps G1-G5; nothing implemented. **Open (flag stays OFF).** |
| B9 | Restore drill and key-revocation drill proven on disposable copies (`test_stage6_drills.py`); **new finding F-B** (restore -> textual CHECK drift in `verify`). Real Staging drill not performed. |
| B2, B11 | `staging/server_preflight.sql` (read-only) written and proven as a mechanism. The **real Staging** version / preload / event-trigger setting is **unknown and unproven** until the preflight is run there. **Open.** |
| B10 | `staging/clock_check.py` (read-only skew check, exit 3 over the limit). Real Staging hosts **unproven**. **Open.** |
| B1 | Re-run on the final commit; see the final report for the run id. |
| B6, B7, B12, B13 | unchanged, open. |
No real Staging was touched. Feature Flag OFF, D4 not executed, no Runtime INSERT revocation, Frozen v4.1 / Amendment 001 unchanged.

## 7. Addendum — Stage 7 (Installer v5)
F-A (B3) and F-B are implemented in Installer v5 (working tree, PG16-tested, **not committed, not CI-verified**): see `docs/design/F1_STAGE7_INSTALLER_V5_CONTRACT.md` and the reports `F1_STAGE7_*`. The Stage 6 hardening script is superseded; the census is strict automatically from version 5. B3 remains open until PG18/real-schema CI is green on a committed SHA.
Owner decisions 2026-11-29: **O-7.1** least privilege — F1 supports only `crypto_sign_verify_detached` for `pinmarket_verifier`; pgsodium's internal roles get no compensating grants and the extension's other capabilities (key management, server keys, TCE) are outside the F1 support scope and not usable in an Installer-v5 database (operators must not expect them). **O-7.2** the function identity ignores argument names (catalog-based contract). See `F1_STAGE7_FA_PGSODIUM_HARDENING_REPORT.md`.


## 8. Addendum — B7 monitoring and alerting proposal (2026-11-30)

B7 is no longer an undefined item: the architecture proposal and runbook have been drafted. The Stage 5 error taxonomy was checked against catalog/services/signed_product_create.py and docs/design/F1_STAGE5_SIGNED_COMMAND_EXECUTION_CONTRACT.md. In particular, 23505 means command digest conflict or nonce reuse, not ordinary exact replay; PM001 is a scope-claim mismatch.

The proposal defines signal groups, severity classes, data-minimization rules, least-privilege monitoring, incident playbooks and acceptance evidence. It deliberately sets no numeric thresholds, SLOs, providers or paging owners without measurements and owner/platform confirmation.

**B7 remains open** pending owner approval, provider/owner selection, measured thresholds, Secret Manager audit integration, alert delivery/noise tests, log-leakage review, read-only observer proof and operational drills. No code, SQL, grants, keys, Staging/Production or Feature Flag changes were made. Feature Flag OFF; D4 not executed.
