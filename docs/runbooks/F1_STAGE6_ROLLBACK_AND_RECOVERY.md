# F1 Stage 6 — Rollback and Recovery Procedure (Staging)

> Readiness document. Nothing here has been executed. **Feature Flag stays OFF; D4 is not performed.** Any step that changes a database or
> a key is **[APPROVAL]**. The Installer has **no downgrade and no repair command by design** (`README.md`, runbook §4).

## 1. Reversibility matrix (read this first)
| Change | Reversible? | How / why not |
|---|---|---|
| Feature Flag ON -> OFF | **Yes, immediately** | Environment setting; legacy ORM path resumes because Runtime INSERT is intact (D4 not done) |
| Application build | Yes | Redeploy previous build; Installer v5 database objects are inert without the flag |
| A signing key becoming usable | Yes (forward-only status) | `transition_key_status(..., 'REVOKED', ...)`: verification fails closed for that key. A revoked key can never be re-activated (by design) |
| Installer-managed objects (roles, functions, schema, tables, grants) | **No in-place downgrade** | Installer refuses an older package than installed; tables are never dropped by it. Only **restore from backup/PITR** returns to the pre-install state |
| `installer_state`, `key_audit_log`, `command_ledger`, `nonce_ledger`, `command_outcomes` rows | **No** | Append-only by trigger (UPDATE/DELETE/TRUNCATE rejected). They are evidence; never edited |
| Products created through the signed path | Not undone by rollback | Normal Products; handled by normal catalog processes (not by the Installer). Their ledger rows remain |
| The legacy history trigger becoming SECURITY DEFINER (v1) | Only by restore | Behavioural change of the legacy path (runbook §3) |
| `pgsodium` extension / preload setting | DBA decision | Removing it makes `consume_signed_command` fail closed (verification cannot run) and Installer `verify` fail |
| D4 | n/a | **Not performed**; has its own rollback plan at its gate |

## 2. Decision tree: what to do on failure
1. **Anything unexpected while the flag is OFF** -> stop, do not continue the checklist, keep the flag OFF, go to R-1.
2. **Signed path misbehaves (wrong result, unexpected error rate, ledger anomaly)** -> R-1 immediately (flag OFF), then R-2 if the key is suspect, then investigate on a restored copy.
3. **Installer install/verify failure** -> the objects phase is one transaction and rolls itself back; do **not** repair by hand. Record output, go to R-3 only if a partial manual change was made outside the Installer.
4. **Suspected key compromise** -> R-2 first, flag OFF second (both within minutes), no further signing.

## 3. Procedures
### R-1 Disable signed Product create (no data change)
1. Set `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0` in the application environment (it is already 0 for all Stage 6 work).
2. Redeploy/restart the application processes; confirm via `python manage.py shell -c "from django.conf import settings; print(settings.CATALOG_SIGNED_PRODUCT_CREATE_ENABLED)"` -> `False`.
3. Legacy Product create smoke test passes (proof S-1).
**Limit:** requests already inside `consume_signed_command` complete or roll back atomically; there is no half state. A client that did not see a result must retry with the **same `command_id`** (semantic replay, re-authorised) — there is no recovery API and none is added.

### R-2 Retire or revoke a signing key **[APPROVAL]**
Connect as the key operator (member of `pinmarket_key_admin`), then call `catalog_security.transition_key_status(<key_id>, 'RETIRING'|'REVOKED', <reason>)`.
* `RETIRING`: still verifies commands issued before `retired_at`; use for planned rotation.
* `REVOKED`: nothing verifies afterwards, including commands signed earlier but not yet consumed. Use for compromise.
Then remove the private seed from the application secret store and rotate per `F1_STAGE6_SECRETS_AND_CONFIGURATION.md` §3.
**Limit:** status transitions are one-way and audited; there is no "undo".

### R-3 Restore the database into a new target **[APPROVAL]**
Use only when the database state itself must return to before step 7 (e.g. the Installer was bypassed, or data corruption is suspected).
1. Flag OFF (R-1); stop application writers.
2. Restore the backup/PITR marker recorded in checklist step 2 **into a new database**, never over the failing one.
3. Select and record one of the two distinct recovery targets:
   - **Pre-install marker:** `installer verify` is expected to report that the database is not installed; do not treat this expected state as a clean installed-state verification. R-4 is a separate approved reinstall step.
   - **Installed-state marker:** run Installer v5 `verify`; it must exit 0. The v5 verifier accepts exactly the five approved CHECK-expression renderings and reports them in its VERIFY NOTE; any other drift fails. See `F1_STAGE7_FB_RESTORE_CHECK_REPORT.md` and `test_stage6_drills.py`.
4. Repoint the application only after the selected recovery target passes the applicable acceptance checks; keep the failed database for forensics.
**Limits:** everything written after the marker is lost, including any ledger rows and Products created after it; cluster-global roles are **not** part of a database restore — they must be inspected (`privilege_census.sql` section 1/2) and reconciled by the DBA; the Installer will not repair them.

### R-4 Re-install after a rollback
Re-run the checklist from step 1 on the restored or fresh database. Never re-use a revoked key id; register a new key.

## 4. Rehearsal requirement (Staging acceptance 4)
Execute R-1, R-2 (on a throw-away key) and both R-3 restore modes on a disposable restored copy; follow `F1_STAGE8_B9_RESTORE_REVOCATION_REHEARSAL.md`. For a pre-install marker, the expected Installer state is “not installed”; for an installed-state marker, Installer v5 `verify` must exit 0 with only its documented five CHECK-expression forms accepted. The rehearsal must also prove that a key revoked after the selected marker remains rejected after restore, including a pre-signed, unconsumed command. This last proof is blocked until the independent revocation reconciliation contract is approved. Mechanism tests on disposable copies are not Staging acceptance.

## 5. Recovery limitations to state in the change record
* No automatic downgrade; the only path back is restore.
* Command/nonce/outcome ledgers remain online with no automatic cleanup; `key_audit_log` is append-only with no automatic deletion. B6 policy baseline is recorded; measured capacity and backup/PITR evidence remain open.
* The Installer never repairs drift: if `verify` fails, the fix is a reviewed, explicit change or a restore — not a script that "makes it pass".


## 6. Stage 8 B9 security clarification — post-marker revocation

A database restore can roll the key registry and `key_audit_log` back to the selected marker. Therefore a key revoked after that marker may appear ACTIVE in the restored database unless the later revocation is independently recovered and re-applied. Removing its private seed from Secret Manager prevents new signatures but does not alone prove that already-signed, unconsumed commands will fail verification against a restored ACTIVE public key.

**Do not assume this gap is solved.** The independent revocation source and restore-time reconciliation contract are not yet selected or proven. B9 remains OPEN until the owner approves that contract and an isolated test demonstrates that a post-marker revoked key remains rejected after restore.

The complete protocol, including the two restore modes and post-restore tests, is in `docs/runbooks/F1_STAGE8_B9_RESTORE_REVOCATION_REHEARSAL.md`.
