# F1 Stage 6 / B6 — Retention, growth and capacity policy

Status: **PHASE-1 RETENTION BASELINE CONFIRMED / CAPACITY SIZING AND ARCHIVAL DESIGN OPEN** (2026-11-30).

Scope: F1 signed Product-create security data in the `catalog_security` schema: command ledger, nonce ledger, command outcomes, and `key_audit_log`. This policy does not define retention for ordinary Catalog/Product data, application logs, backups, or unrelated business records.

## 1. Sources of authority

- **D-F1-7 is binding:** Phase 1 has no automatic deletion/cleanup of Ledger, Nonce or Outcome. Their records are retained persistently to preserve `command_id` uniqueness. Archive/partitioning is a separate future design decision.
- **B5-D4 / DM-100 is binding:** `key_audit_log` is append-only, restricted, and has no automatic deletion. Key material and private seeds must never be stored in audit records.
- The database append-only and privilege boundary remains authoritative. This document does not grant any role permission to UPDATE, DELETE, TRUNCATE, detach, or rewrite these records.
- A backup/PITR retention schedule is a separate operational control. It must not be confused with row-level retention or used to justify deleting live ledger records.

## 2. Phase-1 retention rules

| Data class | Phase-1 rule | Reason / invariant |
|---|---|---|
| Command ledger | Keep all committed rows online; no automatic deletion or mutation | Global stable `command_id` uniqueness and reliable replay/conflict detection |
| Nonce ledger | Keep all committed rows online; no automatic deletion or mutation | Prevent reuse of a previously consumed nonce; preserve security evidence |
| Command outcomes | Keep all committed outcomes online; no automatic deletion or mutation | Replay must resolve to the original committed outcome without a second business effect |
| Key audit log | Keep all rows online; append-only; no automatic deletion | Key lifecycle accountability and restore/revocation investigation |

No fixed time-to-live, row-count cap, or calendar deletion schedule is introduced. The command envelope's short validity window (currently at most five minutes in the design) is **not** permission to delete its ledger/nonce/outcome rows after five minutes: command validity and permanent command identity are different controls.

If storage pressure becomes critical, the response is capacity expansion, alert/incident handling, and controlled scale-up—not ad hoc row deletion, TRUNCATE, or weakening append-only protections.

## 3. Archive and partitioning boundary

Archive/partitioning is **not approved for Phase 1** and must be a separate architecture/implementation gate.

Any future proposal must demonstrate all of the following before implementation:

1. Stable `command_id` uniqueness remains enforceable across the complete retained history, including archived periods. A detached partition or archive file alone is not an adequate uniqueness guard.
2. A replay for an old command can still deterministically distinguish same-ID/same-request from same-ID/different-request and can recover the original outcome under the approved authorization rules.
3. Nonce reuse remains impossible across online and archived history.
4. Key audit history remains append-only, verifiable, access-controlled, and available for incident/restore investigations.
5. Archive export is transactionally consistent, encrypted at rest and in transit, integrity-checked, access-logged, independently restorable, and periodically restore-tested.
6. The online-to-archive transition cannot create a gap, duplicate, or period in which a command ID/nonce is reusable.
7. Partitioning is compatible with every required primary/unique/foreign-key constraint, trigger, lock protocol, installer manifest and supported PostgreSQL major version. No schema change is inferred from this policy.
8. The proposal includes rollback, disaster recovery, legal/contractual retention review, cost and operator procedures, and a fresh security review.

Until a proposal passes those gates and receives explicit owner approval, all four data classes remain online under the Phase-1 rules above.

## 4. Capacity measurement and estimation

No capacity estimate is accepted without measurements from the actual PG18 real-schema shape and a representative workload. Capture a baseline and repeat under a controlled load test.

Measure separately for command ledger, nonce ledger, outcomes, and key audit log:

- row count and rows/day (including peak-day rate);
- table bytes, index bytes, total relation bytes and average bytes/row;
- index-to-table ratio and dead tuples/bloat;
- WAL generated per command and during backup/restore;
- backup size, backup duration, restore duration and PITR recovery point;
- query latency for insert, duplicate command lookup, nonce conflict lookup, replay/outcome retrieval and key-audit investigation;
- disk usage and free capacity at database, tablespace, WAL and backup destinations.

For each relation, calculate a measured daily growth rate:

`daily_growth_bytes = observed_delta_total_relation_bytes / elapsed_days`

For planning horizon H:

`projected_bytes(H) = current_total_relation_bytes + measured_daily_growth_bytes × H`

Use measured peak rates and observed index/WAL/backup amplification for the operational forecast. Do not substitute row payload size for total relation size. Record the workload, observation interval, PostgreSQL version, schema/manifest SHA, test commit and measurement method with every estimate.

The following values remain deliberately unset until evidence exists: production command volume, growth horizon, storage budget, warning/critical free-space thresholds, backup retention duration, RPO/RTO, archive cost and capacity expansion lead time. These are platform/business SLO decisions, not values to invent in a schema document.

## 5. Operational controls required before B6 can be marked fully closed

- Establish an observed baseline from a disposable copy of the real Django-migrated schema.
- Run representative sustained and burst workloads; include duplicate/replay/conflict and key lifecycle events.
- Produce a capacity forecast with low/expected/peak scenarios and explicit assumptions.
- Obtain platform/DBA confirmation of provisioned database, WAL and backup capacity and the expansion process.
- Define backup/PITR retention and RPO/RTO separately; prove restore with the B9 drill.
- Ensure metrics expose per-table row/byte growth without granting Runtime or application identities direct table access.
- Define owner, escalation route and stop/scale-up actions for capacity alerts in B7.
- Verify no routine maintenance job, partition policy, ORM task or operator script attempts to mutate/delete protected rows.

## 6. Required evidence and acceptance

B6 is **policy-baseline confirmed**, but is not fully closed until the measurement and operational controls in section 5 are evidenced and reviewed.

Evidence bundle must contain:
- baseline and load-test measurement report;
- growth forecast and assumptions;
- platform capacity/backup/PITR confirmation;
- B9 restore evidence;
- read-only verification that no cleanup job or privilege path can mutate protected records;
- review/sign-off by owner and DBA/platform operator.

## 7. Explicit safety boundary

This policy authorizes no SQL, migration, Installer change, partitioning, archival job, cleanup job, role/grant change, key action, deployment, Staging operation or Production operation. Feature Flag `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED` remains **OFF**. D4 remains a separate final gate and has not been executed.
