# F1 Stage 8 — B9 Independent Key-Revocation Authority Proposal

**Status: ARCHITECTURE PROPOSAL — NOT OWNER-APPROVED, NOT IMPLEMENTED, NOT OPERATIONALLY VERIFIED.**  
Related finding: DM-107. Proposed decision record: DM-108.  
Feature Flag remains OFF. D4 remains unexecuted. This document authorizes no code, SQL, migration, role/grant, key, Staging or Production change.

## 1. Problem statement

The product database contains the public-key registry and append-only `key_audit_log`. A database restore to a point before a key was revoked can roll both back. The restored public-key row may appear ACTIVE. Removing the private seed from the signer secret store prevents new signatures, but it does not prove that an already signed, not-yet-consumed command will be rejected by a restored ACTIVE public key.

The revocation authority therefore must survive independently of the product database's backup/PITR history. The restored database must not serve the signed-command path until its key state is reconciled against the authoritative revocation history.

## 2. Design principles

1. **Independent failure domain:** revocation evidence must not be stored only in the database being restored. It must also survive loss, rollback or corruption of that database and its ordinary backup set.
2. **Append-only evidence:** revocation events are permanent security evidence. No automatic expiry, overwrite or cleanup. This aligns with the Phase 1 B6 retention baseline.
3. **Fail closed:** if the independent authority cannot be reached, verified, or reconciled, the signed-command path remains disabled.
4. **Event-first ordering:** a revocation event must be durably committed to the independent authority before the database transition is considered complete.
5. **Idempotent reconciliation:** replaying the same event/snapshot must not create a second logical revocation or weaken a revoked state.
6. **No reactivation:** reconciliation only advances a key toward a more restrictive state; it never moves REVOKED to ACTIVE/RETIRING.
7. **Separate key purposes:** the authority's snapshot-signing key is not a Product-command signing key and is held separately from the dedicated Product signer.
8. **No provider assumption:** the storage technology/provider is not selected here. Its immutability, durability, access controls, audit and recovery guarantees must be evaluated before adoption.

## 3. Options considered

### Option A — Independent append-only revocation journal + signed snapshots + restore gate (recommended candidate)

Store each key lifecycle security event in an independent, durable, append-only authority. Periodically or on demand, produce a canonical snapshot containing the current revoked-key set, monotonically increasing sequence/head, event-chain digest and generation time. Sign the snapshot with a dedicated authority key. Keep the latest authoritative head discoverable independently from the restored product database.

During normal revocation, commit the independent event first, then apply the existing one-way database transition and verify the database state. If the database update fails after the external event commits, the operation remains pending and the signed-command path must be disabled until reconciliation completes.

During restore, obtain the latest authoritative head and signed snapshot from the independent authority, verify signature, integrity, sequence and freshness, then reconcile every post-marker event into the restored key registry using a reviewed, idempotent administrative procedure. Only after the database's key states and audit evidence match the authoritative state may the recovery coordinator authorize the signed-command path.

**Advantages:** no external network lookup for every command; fits the current database-verifier architecture; relatively small operational surface; provider-neutral.  
**Costs/risks:** requires a reliable recovery coordinator/startup gate, durable external storage, authority-key custody and a carefully tested reconciliation mechanism. The database alone cannot prove that the external head is the latest; the coordinator must obtain it from the independent authority and fail closed if unavailable.

### Option B — Online independent revocation authority check for every signed command

The verifier obtains authoritative current key status from a separate service/control plane for each command.

**Advantages:** current revocation state is checked at command time; avoids relying solely on a one-time restore reconciliation.  
**Costs/risks:** introduces a network dependency and latency into every command, availability coupling, service authentication, timeout and outage semantics, and a major change to the current Runtime → database function execution path. A check in Django alone is insufficient if the database function remains callable without it or if a race exists between the check and consumption.

**Assessment:** stronger real-time freshness in principle, but disproportionate for Phase 1 unless a later requirement demands online revocation checks.

### Option C — Replicated second database

Keep a second key-registry database or asynchronous replica outside the primary database's backup domain.

**Advantages:** familiar database operations and query model.  
**Costs/risks:** asynchronous lag, split-brain, replication pause, common credentials/administrative failure domain and restoration of an old replica can all reintroduce stale state. Replication alone does not establish a trustworthy latest head or immutable event history.

**Assessment:** not sufficient as the sole revocation authority. It could be a transport/availability mechanism only if paired with independent append-only evidence and anti-rollback controls.

## 4. Recommended candidate flow (Option A)

### 4.1 Normal key revocation

1. An authorized key operator approves a revocation event for a specific immutable key identifier and reason code.
2. Quiesce signed-command ingress and drain or conclusively fence in-flight signed-command transactions before the authority event is committed. The gate must be outside the product database restore domain. If traffic cannot be quiesced/fenced, do not claim the revocation is effective yet.
3. The control-plane workflow writes the event to the independent append-only journal. The event includes a unique event ID, key ID, event type, monotonic sequence, prior-head reference, timestamp, actor/approver evidence and canonical payload digest. It contains no private seed.
4. The authority confirms durable commit and returns a verifiable event receipt/head.
5. Only then does the controlled workflow apply the one-way REVOKED transition to the product database using the existing key-admin boundary.
6. It verifies that the key is REVOKED and the database audit event corresponds to the external event.
7. If step 5 or 6 fails, mark the workflow pending, keep the signed-command path disabled, alert operators and retry idempotent reconciliation. Do not report revocation as fully completed until both authorities agree.

The exact two-person ceremony, approver identities and authority key custody remain governed by B5; no names or provider are selected by this proposal.

### 4.2 Snapshot and anti-rollback

- The authority produces a canonical snapshot over all keys and lifecycle states needed for safe recovery, not only a list of recent changes.
- Snapshot includes a strictly increasing sequence/head, previous-head digest, event-chain digest, creation time and format version.
- A dedicated authority signing key signs the snapshot. Its public verification key is pinned through a separately reviewed trust/bootstrap mechanism; it is not the Product signing key.
- The recovery coordinator obtains the latest head directly from the independent authority, not from the restored database or backup.
- A stale, unsigned, invalid, lower-sequence or unverifiable snapshot is rejected. If the authority is unavailable, signed-command recovery remains blocked.
- Sequence comparison against the restored database is useful for detecting rollback, but the external latest head is authoritative. Never accept a snapshot merely because its sequence is greater than the restored local value.

### 4.3 Restore and reconciliation

1. Restore into a new isolated target; keep application writers and signed-command path disabled.
2. Verify the external authority's latest head and signed snapshot.
3. Compare restored key registry and audit history with the authoritative snapshot/event stream.
4. For every externally REVOKED key, ensure the restored database cannot leave it ACTIVE or RETIRING. Apply the supported one-way transition through a restricted, audited operator path. If the existing API cannot safely perform idempotent reconciliation, stop and design a separately reviewed operation; do not edit tables directly.
5. Reconcile missing post-marker retirement/revocation events in order, preserving event IDs and external receipts in the recovery evidence. Revocation always dominates retirement/active status.
6. Verify a pre-signed but unconsumed command from every revoked test key is rejected after restore, with no Product/history/ledger/nonce/outcome write.
7. Verify no revoked key can be reactivated and its private seed is unavailable to the signer.
8. Only the recovery coordinator may mark the target ready after all checks pass. The readiness authorization must be bound to the exact target identity, restore generation/marker, candidate release and authority head. It must not be reusable for another database or older restore.
9. If any check fails or the authority is unreachable, do not open signed-command traffic. Keep Feature Flag OFF.

## 5. Required enforcement and trust boundaries

- The recovery gate must be outside the restored database's rollback domain. A readiness marker stored only inside that database is not sufficient.
- Application startup/deployment orchestration must not enable signed-command traffic solely because a local database flag says “ready”.
- The current Runtime role must not gain access to the external journal, authority signing key or key-admin operation.
- The dedicated Product signer must not have permission to publish, alter or delete revocation events.
- Database key registry and `key_audit_log` remain the local enforcement/audit projection; the independent authority is the recovery source of truth.
- A Django-only precheck is not an acceptable enforcement proof while the database function can be invoked independently or a check/use race remains.
- This proposal does not yet specify an endpoint, schema, token format, storage product, replication protocol or code design. Those require a separate approved implementation contract.

## 6. Failure matrix

| Failure | Required behaviour |
|---|---|
| Independent journal unavailable before revocation | Do not complete revocation workflow; escalate incident; do not claim successful revocation |
| External event committed, DB transition fails | Event remains authoritative; signed-command path disabled until DB catches up |
| Snapshot signature/integrity invalid | Reject snapshot; keep signed-command path disabled |
| Snapshot/head stale or lower than external latest head | Reject; do not use restored DB's head as fallback |
| Authority unavailable during restore | Recovery remains blocked; no signed-command traffic |
| Revoked key absent from restored registry | Stop for reviewed reconciliation; never silently skip it |
| Restored key ACTIVE but external authority says REVOKED | Reconcile to REVOKED, verify pre-signed command rejection |
| Duplicate event/snapshot delivery | Idempotent no-op after matching evidence; any conflicting reuse fails closed |
| Authority signing key suspected compromised | Suspend trust in snapshots, rotate/re-anchor authority trust under separate two-person ceremony, keep signed-command path disabled until re-established |

## 7. Acceptance tests required before B9 closure

1. Revoke a throw-away key after the selected backup marker; restore the earlier marker into a new target.
2. Obtain and verify the latest external snapshot/head and reconcile it.
3. Prove the restored key is REVOKED and a pre-signed, unconsumed command is rejected.
4. Prove no Product, history, command ledger, nonce ledger or outcome row is created by the rejected command.
5. Replay the same external event twice; prove idempotency and no duplicate logical transition.
6. Attempt stale snapshot, lower sequence, altered payload, invalid signature, duplicate event ID with different content and unavailable authority; all must fail closed.
7. Simulate external event commit followed by database outage; prove signed-command traffic stays disabled until reconciliation.
8. Simulate database transition before external journal commit; the workflow must prevent this ordering or detect and block completion.
9. Simulate concurrent signed-command attempts during revocation; prove ingress is quiesced and in-flight work is drained/fenced before the authority event becomes effective.
10. Verify the readiness authorization is target/restore/release/head-bound and cannot be replayed for a different target.
11. Verify external journal and snapshot evidence survives loss/rollback of the product database and its ordinary backup.
12. Review audit completeness, operator separation, access logs, secret redaction, backup/recovery of the authority itself and restore duration.

## 8. Deferred implementation decisions

The owner has approved Option A as the provider-neutral architecture baseline (DM-108). The following choices remain deferred and are not implied by that approval:

- Select the independent authority storage/control-plane provider after provider-neutral requirements and failure-domain evidence are reviewed.
- Specify trust-anchor bootstrap, authority snapshot-signing key custody, backup and recovery ceremony.
- Select the recovery coordinator and external enforcement point that blocks signed-command traffic until reconciliation.
- Define named operator/approver/observer roles and the detailed operational ceremony.
- Decide the journal replication and durability acknowledgement policy, including whether synchronous replication to a second failure domain is required.
- Select concrete API/transport, canonical encoding, digest/signature algorithms and snapshot distribution mechanism.

These choices must conform to the binding contract in `docs/design/F1_STAGE8_B9_INDEPENDENT_REVOCATION_AUTHORITY_CONTRACT.md` and be resolved before implementation/provider commitment. B9 remains OPEN until implementation and isolated restore/concurrency proof pass. No schema, SQL, migration, code, key, role/grant or deployment change is authorized.
