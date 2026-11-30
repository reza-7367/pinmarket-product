# F1 Stage 8 — B7 Monitoring & Alerting Architecture

Status: Proposed architecture baseline; owner approval, implementation and operational acceptance remain open.
Date: 2026-11-30
Scope: F1 signed Product-create path, PostgreSQL security boundary, signing component and readiness operations.

## 1. Purpose and safety boundary

B7 defines detection and response for security, correctness, reliability, signing/key-custody, capacity and clock-health conditions. Monitoring is observational and must preserve B5 signing isolation and B6 append-only retention.

Feature Flag CATALOG_SIGNED_PRODUCT_CREATE_ENABLED remains OFF. D4 Runtime INSERT revocation remains not executed. Stage 7 acceptance is not deployment approval.

This proposal does not authorize code/schema changes, database grants, Staging/Production access, key operations, D4 or flag enablement. Monitoring must not grant Runtime access to protected ledgers, add a second write path, automatically retry rejected commands, or automatically revoke keys. It must never delete/truncate/mutate B6 records.

## 2. Verified SQLSTATE and application error taxonomy

The mapping below was checked against catalog/services/signed_product_create.py and docs/design/F1_STAGE5_SIGNED_COMMAND_EXECUTION_CONTRACT.md.

| Code | Established meaning | Monitoring interpretation |
|---|---|---|
| 42501 | Authorization denied by verifier; PostgreSQL insufficient privilege for an unauthorized DB operation | Security signal. Classify by DB role, approved function/operation and source context. Privileged-role or protected-object violations are urgent. |
| 22000 | Signed-envelope verification failure: signature, key eligibility or validity-window failure | Security signal. Never disclose the fine-grained reason to an untrusted caller. |
| 22023 | Invalid input, envelope or digest arguments | Validation/abuse signal; trend by caller class and deployment. |
| 23505 | command_id/digest conflict or nonce reuse | Correctness/security signal. Not synonymous with exact replay; normal exact replay should be counted separately. |
| PM001 | Signed scope claim differs from authority resolved by verifier | Security signal; repeated/anomalous sources require investigation. |
| 23503 | Referenced Category is missing | Domain/data-integrity signal. |
| 25000 | Signed execution attempted outside required READ COMMITTED isolation | Reliability/configuration signal. |
| 40P01 | PostgreSQL deadlock detected | Reliability/concurrency signal. |

The Django adapter maps 42501 to PermissionDenied; 22000, 22023, 23505, PM001, 23503 and 25000 to SignedCommandRejected. Other database errors are re-raised. Preserve original SQLSTATE in protected telemetry even when the application response is normalized.

A single 23505 is not automatically an incident. Exact replay returns the recorded result; command digest conflict and nonce reuse are rejected. Metrics must distinguish replay from conflict where the verifier can safely expose that classification. Do not infer a successful replay from a generic uniqueness error.

## 3. Signal catalogue

### 3.1 Signed-command outcomes
Track attempts, successes, rejected attempts, exact replays, command conflicts, nonce reuse, normalized rejection class, end-to-end/verifier latency, missing/invalid command_id, isolation failures, application exceptions after verifier return, and the invariant that no more than one business effect occurs per command identity.

### 3.2 Database security boundary
Observe 42501 by database role and normalized operation; unexpected direct DML/DDL against protected objects; Runtime execution outside catalog_security.consume_signed_command; changes to owners, ACLs, PUBLIC grants, SECURITY DEFINER attributes, pinned search_path, triggers, constraints, Installer manifest state and protected-role identity. Use existing read-only census/verification mechanisms where possible. Do not grant Runtime access to protected tables to simplify monitoring.

### 3.3 Signing and key custody
Observe signing-component availability, identity, deployment revision, latency and failures; Secret Manager access principal/resource/result/time/source; key creation, activation, retirement and revocation ceremonies; unexpected access by Web Workers or Runtime identity; mismatch between expected and observed key ID/public-key fingerprint. Secret Manager vendor and audit integration are not yet selected. Never log private seeds, secret values, signatures, full envelopes or raw payloads.

### 3.4 Capacity and reliability (B6 dependency)
Observe row counts and relation/index bytes for command_ledger, nonce_ledger, command_outcomes and key_audit_log; daily/peak growth; dead tuples/bloat; DB/tablespace/WAL free capacity; WAL volume; backup size/completion; restore duration/PITR evidence; connection saturation, transaction age, lock waits, deadlocks and service availability. B6 records are append-only. Capacity response is investigation, scale-up and, if necessary, holding rollout/flag enablement under an approved procedure—never deletion or truncation.

### 3.5 Clock and environment
Observe app/DB/host clock offset and synchronization, database/extension versions, pgsodium availability/configuration, signing/app/database revision alignment, and authoritative Feature Flag state.

## 4. Severity model

| Severity | Meaning | Example response |
|---|---|---|
| SEV-1 Critical | Confirmed/suspected key compromise, unauthorized signing identity, protected-boundary bypass, unexpected Runtime privilege expansion, or duplicate business effect | Immediate security/operations escalation; preserve evidence; contain under approved incident procedure; hold rollout. Key revocation is a separate controlled ceremony, never an automatic alert action. |
| SEV-2 High | Sustained signer/verifier failure, anomalous rejection pattern, repeated unexpected command/nonce/scope conflicts, significant contention or imminent capacity exhaustion | Prompt on-call investigation; mitigate; hold rollout/flag enablement if correctness or security is threatened. |
| SEV-3 Warning | Elevated validation failures, latency/growth/bloat trend, backup delay, clock drift trend or telemetry gaps | Operator review/ticket within an approved response window. |
| SEV-4 Informational | Expected exact replay, ordinary user authorization denial, routine successful ceremony | Dashboard/audit only unless correlated with anomaly. |

No numerical thresholds, SLOs, paging windows or response-time promises are selected here. They require measured workload, platform capability and owner-approved support model.

## 5. Threshold design requirements

For each alert, document source/definition, baseline and workload profile (normal/peak/burst), expected rate and variance, threshold/window/persistence/hysteresis/deduplication, severity, false-positive analysis, owner/on-call route, acknowledgement/escalation, runbook and test evidence.

Specific rules:
- 42501: distinguish ordinary user authorization denial from privileged-role failure and direct protected-object access. A privileged identity violating the boundary may be critical; user denials require rate/context analysis.
- 23505: separate exact replay, command digest conflict and nonce reuse. Do not page on ordinary replay; calibrate conflict bursts against retry/concurrency behaviour.
- 22000/PM001: correlate by deployment and caller class; never expose detailed verification reason to caller.
- Lock waits/40P01: derive thresholds from measured transaction latency and concurrency evidence.
- Ledger/audit growth: derive exhaustion forecasts from B6 measurements and confirmed usable capacity. No TTL is a response.
- Secret access: unexpected principal or access outside approved ceremony/deployment identity is high severity; routing depends on provider audit capability.
- Clock skew: derive tolerance from final validity-window policy and platform evidence; do not invent one.

## 6. Telemetry and data minimization

Events should carry UTC timestamp and clock-health status, component/deployment revision, normalized event/result/severity, SQLSTATE/rejection class, DB role and approved function where relevant, and correlation ID. command_id may appear only in access-controlled structured logs when operationally necessary; never as a metric label. Key ID/public-key fingerprint only if approved as safe metadata.

Never record private seeds, secret values, passwords/tokens/connection strings, signatures, full envelopes, raw Product payloads, bound SQL values, customer personal data or unnecessary actor/Category identifiers. Do not place secrets in traces, exception text, crash dumps or alert notifications.

Metrics use bounded labels only (operation, normalized outcome, SQLSTATE, component, deployment revision). Do not use command_id, actor_id, Category ID, nonce, correlation UUID, payload digest or IP as labels. Logs must be structured, access-controlled, encrypted in transit/at rest, time-synchronized and access-audited. Operational log retention is a separate policy from B6 ledger retention.

## 7. Monitoring architecture and least privilege

Logical separation:
1. Application emits normalized business/adapter events.
2. Dedicated signer emits health and key-access audit events.
3. PostgreSQL/platform emits security, lock, availability and capacity telemetry through a dedicated read-only observer.
4. Collector/alert manager correlates and routes notifications.
5. Dashboards/runbooks are read-only except separately authorized incident actions.

Monitoring identity must not own protected objects and must not receive DML. Prefer database-native telemetry, aggregate counters and narrowly scoped read-only views/exporters reviewed independently. Any new view/function/grant is a future implementation change requiring separate privilege review and explicit approval. Runtime remains limited to the approved signed-command entry point.

## 8. Incident playbooks

### Suspected signing-key compromise
Preserve evidence; identify key ID, signing identity, deployment and time window without exposing key material; keep flag OFF/hold rollout; follow the approved two-operator revocation/replacement ceremony; prove revoked-key rejection and recovery on a disposable/restored environment; record impact. Never delete ledger/audit history.

### Runtime privilege or protected-boundary drift
Preserve Installer verification and privilege-census output; identify role/object/grant/function/revision; keep flag OFF/hold rollout; do not improvise live grants or revocations; use approved DBA/security rollback path. D4 remains separate.

### Command conflict, nonce reuse or suspected duplicate effect
Distinguish exact replay from digest conflict and nonce reuse; correlate with restricted identifiers; verify at most one committed effect per command identity; follow B8 stable retry contract and do not create a new command_id merely to conceal an unknown outcome; escalate repeated conflicts or duplicate effects.

### Capacity pressure
Compare growth with B6 baseline; confirm DB/tablespace/WAL/backup capacity with DBA/platform owner; expand capacity or hold rollout through approved change process. Never delete, truncate, mutate or silently archive B6 records.

### Backup/restore or monitoring outage
Treat missing telemetry as loss of assurance, not evidence of health. Restore observability through approved configuration/backup path and complete B9 restore/revocation re-application drill on a disposable restored copy before Staging acceptance.

## 9. B7 acceptance evidence

B7 remains open until evidence includes:
- approved event taxonomy and SQLSTATE/application mapping;
- dashboard and alert definitions with measured thresholds, owners and on-call routes;
- synthetic trigger, delivery, acknowledgement, resolution and recovery tests for critical/high alerts;
- noise tests proving expected replay and ordinary authorization denials do not page;
- tests for signature failure, scope mismatch, command conflict, nonce reuse, privilege drift, deadlock/lock wait, capacity growth, secret-access anomaly and clock skew;
- log/trace review proving no seed, secret, signature, envelope or raw payload leakage;
- monitoring identity privilege census proving least privilege and no Runtime grant expansion;
- owner/security/operations review of runbooks, escalation and safe-stop actions;
- platform/DBA confirmation of telemetry availability and access/retention controls;
- B6 measurements and B9 restore evidence integrated into thresholds and recovery.

A design document or dashboard screenshot alone is not acceptance evidence.

## 10. Open dependencies

Monitoring/logging/tracing/paging provider; named operational/security owners and primary/secondary on-call; log/trace retention/access policy; Secret Manager provider and audit export (B5); approved clock tolerance (B10); workload/capacity baselines and SLOs (B6); command_id logging scope; read-only observer/exporter design and grants; Staging-like alert and incident-drill environment.

## 11. Current disposition

B7 proposal drafted; owner approval and all implementation/evidence gates remain open. No alert activation or Staging start is authorized. Feature Flag remains OFF; D4 remains not executed. No code, SQL, migration, role/grant, key, Staging or Production change was made.
