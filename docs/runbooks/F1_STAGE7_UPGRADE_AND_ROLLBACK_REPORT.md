# F1 Stage 7 — Upgrade v4 -> v5 and rollback report

Status: tested on PostgreSQL 16 (synthetic). **No real database was upgraded.** Not run on PG18 / CI.

## Upgrade paths proven (`test_installer_v5.py::UpgradeV4ToV5Tests`, `RestoreV5Tests`)
| Scenario | Result |
|---|---|
| Healthy v4 (frozen v4 package) -> v5 | succeeds; `installer_state` = `4,5` (append-only); PUBLIC loses pgsodium access; verifier has exactly its two grants; key registry/audit/ledger counts identical; extension roles' grants identical; catalog_security + domain snapshot identical to before; state equals a fresh v5 install |
| Re-run v5 (twice) | no change (snapshot + pgsodium ACL + state rows identical) |
| v4 with drift (extra Runtime grant) | `VERIFY FAILED` before any change; snapshot, pgsodium ACL, state unchanged; nothing repaired |
| v4 hand-hardened with the Stage 6 script | treated as drift; fails closed; nothing changed |
| Restored v4 copy -> v5 | succeeds (pre-upgrade verification tolerates only the five approved restore forms) |
| Tampered/missing `manifest_v4.json` | refused (pinned checksum) |
| v4 package against v5 estate | refused (newer version installed) |
| v3 estate -> v5 package directly | refused (`no upgrade path from installed version 3 to 5`), nothing changed (v3 -> v4 -> v5 is the only path) |
| v3 estate -> frozen v4 package | still works (older upgrade tests kept, now against the frozen v4 package) |

## Rollback points proven
* Pre-upgrade verification failure: no change.
* pgsodium precondition failure (`pgsodium.enable_event_trigger = on`): no change.
* **Failure after the hardening ran** (a role holds a direct pgsodium grant, so the final verification fails): the whole transaction is rolled back — PUBLIC USAGE/EXECUTE are back, no verifier grants, no state row, snapshot identical.
The installer never repairs drift and never commits a partially applied v5.
Limit: there is no deterministic fault-injection point *between* the REVOKEs and GRANTs of `apply_v5` (an event trigger would be rejected by the v4 pre-verification as unapproved). That window relies on the same single-transaction mechanism that the three proven boundaries exercise (the final-verification failure rolls back the REVOKEs, the GRANTs and the state row together).

## Rollback after a COMMITTED upgrade
v5 changes only pgsodium ACLs and one append-only state row. The supported rollback remains database-level (R-3 restore from backup, rehearsed on a disposable copy). Re-granting PUBLIC would itself be flagged as drift and is **not** an accepted rollback. Restoring a pre-upgrade backup gives a v4 estate again (F-B no longer blocks verifying it: a restored v4 copy is upgradeable).
