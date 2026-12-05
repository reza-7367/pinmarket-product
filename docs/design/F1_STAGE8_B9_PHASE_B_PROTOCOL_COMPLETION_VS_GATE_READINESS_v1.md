# F1 Stage 8 — B9 Phase B Protocol Completion and Recovery-Gate Readiness Contract

**Status:** Phase B design supplement — proposed, provider-neutral, not independently approved.  
**Review finding:** PB-07.  
**Parents:** DM-108/109/110/113/114/116 and PB-01 Recovery Gate/Fencing interface.  
**Scope:** separate protocol-completion evidence from restore/readiness authorization, exact authorization binding, one-time consumption, invalidation and ingress state.  
**Not authorized:** implementation, code, SQL/schema/migrations, roles/grants, provider selection, credentials/keys/secrets, infrastructure, Staging/Production access, restore, D4, deployment or Feature Flag changes.  
**Feature flag:** CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0 — MUST remain OFF.

## 1. Non-equivalence rule

The following are separate facts and must never be represented by one boolean, status or receipt:

1. **ADVANCEMENT_COMPLETE:** the exact immutable revocation advancement has durable journal, checkpoint, Registry and both Witness PREPARED/COMMITTED evidence, and the required current trust/head checks pass.
2. **LOCAL_REVOCATION_RECONCILED:** the one-way local REVOKED projection, matching append-only audit evidence and signer key-disablement evidence have been verified for the exact external event.
3. **RESTORE_EVIDENCE_VERIFIED:** the complete evidence bundle for one exact restore target, marker/generation and candidate release has passed independent verification.
4. **READINESS_AUTHORIZED:** the external Recovery Gate has issued a separate one-time authorization for one exact target and evidence state.
5. **ACTIVATION_PENDING:** the one-time authorization is reserved for one activation_id; no lease or ingress is active.
6. **LEASE_ISSUED:** the external Gate has consumed the authorization and issued a generation-bound lease; DB activation remains pending.
7. **ADMISSION_AUTHORIZED:** the DB execution boundary has verified/activated the exact lease and returned a durable activation receipt; external ingress remains denied.
8. **INGRESS_ENABLED:** the external Gate has verified the DB activation receipt and enabled only the exact target/release/generation.
9. **ROLLOUT_APPROVED:** the separate Phase J owner/security/DBA decision authorizing a particular release/environment and any separately controlled Feature Flag or deployment action.

No earlier fact implies a later one. In particular:

- ADVANCEMENT_COMPLETE is not local projection completion.
- ADVANCEMENT_COMPLETE is not restore readiness.
- RESTORE_EVIDENCE_VERIFIED is not READINESS_AUTHORIZED.
- READINESS_AUTHORIZED is not authorization to deploy or enable the Feature Flag.
- A consumed readiness authorization does not replace the separate Phase J rollout approval.

## 2. Protocol completion record

The advancement protocol result is immutable and binds:

- protocol version and immutable advancement_id;
- authority_id and authority_generation;
- journal_generation;
- trust_epoch and manifest_sequence;
- event_id/sequence and exact journal head;
- checkpoint_id/sequence/digest;
- Registry generation and exact Registry commit receipt ID/digest;
- both Witness identities/history generations;
- both PREPARED receipt IDs/digests and both matching COMMITTED receipt IDs/digests;
- canonical request digest and final evidence digest;
- authenticated verifier identity and verification result.

ADVANCEMENT_COMPLETE may be recorded only after all required evidence is durable and independently verified. A timeout, local DB status, Registry CAS alone, one Witness, a timestamp or a derived in-memory flag cannot produce this state.

The completion record is an evidence statement about that exact advancement. It is not a capability token and cannot be submitted as permission to admit signed Product commands.

## 3. Readiness authorization record

### 3.1 Required immutable binding

A readiness authorization is created by the external Recovery Gate only after all applicable independent evidence and policy checks pass. It binds at minimum:

- protocol version;
- immutable readiness_authorization_id and one-time consumption identity;
- gate_lease_id for the generation-bound execution capability issued only after successful consumption (distinct from readiness_authorization_id);
- gate_id and current gate_generation;
- authority_id and authority_generation;
- journal_generation and Registry generation;
- trust_epoch and manifest_sequence;
- latest verified journal head sequence/digest;
- checkpoint sequence/digest;
- exact Registry receipt digest and both Witness COMMITTED receipt digests;
- exact local revocation-projection evidence digest and signer-disablement evidence digest, where applicable;
- exact restore target identity, restore_generation and restore_marker, where the operation is a restore;
- exact candidate release/build identity;
- restore_evidence_id and canonical evidence-bundle digest, where applicable;
- operation/policy context and policy version;
- authenticated authorizing principal and authorization context;
- canonical authorization request digest.

For a non-restore readiness operation, restore-specific fields are explicitly marked not applicable; they must not be omitted ambiguously or inferred from Product DB state.

A single evidence_digest may commit to the complete evidence bundle, but the authorization record must also expose the identity references/digests necessary for independent verification and incident analysis. No field may be rebound after issuance.

### 3.2 One-time and anti-replay properties

- readiness_authorization_id is immutable and globally unique within the gate authority.
- The authorization is bound to exactly one gate_generation, authority generation, target, release, trust state, head and evidence digest.
- It may be consumed once, only by the designated authoritative ingress/deployment boundary.
- Same authorization ID and same consumption request returns the original consumption result; same ID with changed target/generation/digest is a permanent conflict.
- A consumed, invalidated, superseded or stale authorization can never be reactivated.
- A lost response is reconciled by querying the original authorization ID and consumption identity. The caller must not mint a replacement ID or infer that consumption did not occur.
- There is no reusable READY boolean, static API token or Product DB flag that substitutes for the one-time authorization.

No fixed time-to-live is selected here. If policy later requires expiry, the expiry rule must use a trusted monotonic policy and be separately reviewed; wall-clock timestamps alone cannot establish freshness.

## 4. Gate state refinement

The protocol evidence state and gate admission state are independent state machines.

### 4.1 Protocol evidence state

- **PENDING:** required advancement evidence is incomplete or unresolved.
- **ADVANCEMENT_COMPLETE:** exact journal/checkpoint/Registry/two-Witness evidence is complete and current.
- **CONFLICT/BLOCKED:** evidence is contradictory, stale, missing or unverifiable.

### 4.2 Recovery Gate state

| State | Meaning | Signed-command admission |
|---|---|---|
| CLOSED | Default or deliberately closed; no valid readiness authorization is active | Denied |
| QUIESCING | New admissions denied; prior-generation transactions are drained/fenced | Denied |
| RECONCILING | Independent revocation/restore evidence is being reconciled | Denied |
| READY | All applicable evidence passed and one exact unused readiness authorization has been issued | Denied |
| ACTIVATION_PENDING | The exact authorization is reserved for one activation attempt; DB projection preparation is pending or in progress | Denied |
| LEASE_ISSUED | The external Gate has consumed the authorization and issued a generation-bound lease; DB-side lease activation is not yet proven | Denied |
| ADMISSION_AUTHORIZED | The DB execution boundary has verified/activated the exact lease and returned a durable activation receipt; external ingress is still denied pending receipt verification | Denied at external ingress |
| INGRESS_ENABLED | The external Gate has verified the DB activation receipt and enabled only the exact bound target/release/generation | Allowed only for the exact bound target and gate generation |
| BLOCKED | Any evidence, trust, freshness, fencing, activation or policy invariant is uncertain/failed | Denied |

READY, ACTIVATION_PENDING, LEASE_ISSUED and ADMISSION_AUTHORIZED are never externally ingress-open states. A durable DB activation receipt is required before the external ingress controller can enable traffic. The application Feature Flag remains an independent control and MUST remain OFF until separate explicit rollout authorization.

### 4.3 Allowed readiness transitions

- RECONCILING → READY: only after all applicable evidence, current trust/head checks, exact target/release binding and readiness policy pass; the Gate issues a one-time authorization.
- READY → ACTIVATION_PENDING: reserve the exact authorization for one immutable activation_id; do not issue a usable lease or admit traffic.
- ACTIVATION_PENDING → LEASE_ISSUED: only after the DB Gate-control boundary returns the exact durable projection-preparation receipt; the external Gate atomically consumes the one-time authorization and issues a lease bound to the exact target/generation and activation_id.
- LEASE_ISSUED → ADMISSION_AUTHORIZED: only after the DB execution boundary verifies the lease and target binding, activates the exact local projection under the L0 control barrier, and returns a durable activation receipt. External ingress remains denied.
- ADMISSION_AUTHORIZED → INGRESS_ENABLED: only after the external Gate verifies the exact DB activation receipt and current external Gate/lease state, then enables the exact ingress target and records a durable ingress-enable receipt.
- READY/ACTIVATION_PENDING/LEASE_ISSUED → CLOSED: explicit invalidation, new safety event, authorization superseded or controlled close; any issued lease is invalidated by a newer generation.
- ADMISSION_AUTHORIZED/INGRESS_ENABLED → CLOSED: new revocation, restore, target/release/head/trust/generation change, policy invalidation or administrative safety close.
- Any state → BLOCKED: unknown outcome, conflicting evidence, stale generation, trust failure, missing proof, replay or inability to establish current state.
- BLOCKED → CLOSED: authenticated audited recovery with a new gate generation; it does not issue or consume readiness by itself.

No transition is inferred from protocol COMPLETE. No operator can set READY, ACTIVATION_PENDING, LEASE_ISSUED, ADMISSION_AUTHORIZED or INGRESS_ENABLED by changing Product DB state.

## 5. Readiness and activation operations

### 5.1 evaluate_readiness

**Caller:** separately authorized recovery/deployment coordinator, never Product Runtime, Django Web Worker or Product signer.

**Input:** exact operation context, target identity, restore generation/marker when applicable, candidate release, authority/generation, current gate generation, trust epoch/manifest sequence, latest journal/checkpoint/Registry head, both Witness receipts, local projection/signer evidence where applicable, restore evidence bundle and policy version.

**Preconditions:**
- gate is RECONCILING and ingress is denied;
- all applicable journal/checkpoint/Registry/Witness and trust evidence is independently current;
- local projection and signer-disablement evidence are verified where required;
- exact target, restore marker/generation and candidate release are immutable;
- no unresolved advancement, transaction, projection or recovery operation remains;
- no newer revocation, head, trust or generation change has invalidated the evidence.

**Effect:** evaluate the complete readiness policy and create a durable immutable authorization record only if every condition passes. It does not consume the authorization or enable ingress.

**Result:** READINESS_AUTHORIZED record with exact binding tuple and durable authorization receipt, or a fail-closed pending/rejected/blocked result identifying missing evidence classes.

### 5.2 reserve_readiness_consumption

**Caller:** separately authorized Gate coordinator.

**Input:** readiness_authorization_id, immutable activation_id, exact target/generation binding and request digest.

**Preconditions:** authorization exists, is unused and not invalidated; all bindings match current external Gate state; no newer revocation, restore, trust/head transition or gate generation has superseded it.

**Effect:** atomically reserve the one-time authorization for this activation_id and transition READY → ACTIVATION_PENDING. It does not issue a usable GateAdmissionLease, activate local DB admission or enable ingress.

**Result:** durable reservation receipt. Exact retry with the same activation_id and digest returns the same receipt; changed semantics conflict. Unknown outcome is resolved by authenticated lookup using the same activation_id.

### 5.3 prepare_gate_projection

**Caller:** a separately authorized Gate-control DB identity; never application Runtime or Product signer.

**Input:** reservation receipt, exact target identity, candidate release, gate_generation, trust/head binding and activation_id.

**Effect:** acquire exclusive L0, verify current external Gate reservation and exact target binding, write a non-admitting local projection state ACTIVATION_PENDING, and commit a durable projection-preparation receipt. It must not set the projection to ADMISSION_AUTHORIZED. The operation takes no Category, User, Scope, Assignment, key or ledger locks.

**Result:** durable receipt binding target, release, generation, activation_id and projection digest. The operation is idempotent and queryable after an unknown outcome.

### 5.4 consume_readiness_authorization_and_issue_lease

**Caller:** external Recovery Gate authority.

**Input:** exact readiness_authorization_id, activation_id, reservation receipt and DB projection-preparation receipt.

**Preconditions:** the reservation is current; the DB receipt is authentic and matches the exact target/generation; no invalidation or newer generation exists.

**Effect:** atomically consume the one-time readiness authorization in the external Gate and issue a generation-bound GateAdmissionLease bound to the exact activation_id, target, release, authority/generation, gate_generation, trust/head state and PRODUCT_CREATE purpose. This external atomicity does not imply atomicity with PostgreSQL.

**Result:** durable external consumption receipt and GateAdmissionLease identity/digest. The lease is not yet sufficient for admission until the DB execution boundary activates it.

### 5.5 activate_gate_lease

**Caller:** Gate-control DB identity.

**Input:** exact GateAdmissionLease, external consumption receipt, activation_id and DB projection-preparation receipt.

**Effect:** under exclusive L0, verify the authenticated lease, trust pin, exact target identity, current generation and all receipt bindings; activate the local projection for that exact lease/generation and return a durable DB activation receipt. Any missing, stale, mismatched or unverifiable fact leaves the projection non-admitting.

**Result:** durable activation receipt binding lease_id/digest, activation_id, target, release, generation and projection digest. Exact retry returns the original result; changed content conflicts.

### 5.6 enable_external_ingress

**Caller:** external Recovery Gate ingress controller.

**Input:** exact DB activation receipt and current external Gate/lease state.

**Effect:** enable only the exact target/release/generation after independently verifying the activation receipt and confirming that the lease remains current. No stale cache or Product DB row may enable ingress.

**Result:** durable ingress-enable receipt and INGRESS_ENABLED state. If the controller, Gate or target state is uncertain, ingress remains denied and the state cannot be inferred from DB projection alone.

### 5.7 get_readiness_activation

Authenticated lookup by readiness_authorization_id or activation_id returns the immutable request, reservation, projection-preparation, consumption, lease, DB activation and ingress-enable receipts. Unauthenticated absence, stale cache or Product DB state is not proof of absence, non-consumption or readiness.

**Distributed failure rule:** these steps are a receipt-driven cross-domain protocol, not one distributed atomic transaction. Every operation has an immutable idempotency identity; unknown outcomes are queried using the same identity; no retry creates a new activation implicitly. Any partial completion, receipt mismatch, target uncertainty, restore, gate-generation change or loss of trust leaves ingress denied and transitions to CLOSED or BLOCKED according to the authoritative Gate policy.

## 6. Invalidation and freshness rules

The Gate invalidates unused or reserved authorization, any unactivated lease, and active admission when any of the following occurs. If local DB projection preparation or lease activation has already occurred, Gate-control must close/fence that projection under exclusive L0 and obtain a durable closure receipt before any later readiness cycle; if this cannot be proven, the Gate remains BLOCKED and ingress denied:

- a new revocation event or unresolved revocation operation;
- new journal head, checkpoint, Registry advancement or changed Witness continuity state;
- trust epoch, manifest sequence, Root/ERA trust or signing-key purpose/status change;
- authority_generation, journal_generation, Registry generation or gate_generation change;
- restore start, new restore marker/generation or target identity change;
- candidate release/build change;
- local key projection or signer-disablement evidence is withdrawn, contradicted or no longer current;
- new fencing anomaly, unresolved in-flight transaction, gate uncertainty or loss of independent trust/head freshness;
- a required evidence receipt is revoked, superseded or found invalid;
- policy version changes or a required acceptance condition ceases to hold;
- authorization is consumed, invalidated or superseded.

Invalidation is monotonic and durable. It records the old authorization ID, activation_id, any lease_id, cause, prior/new gate generation, affected target and evidence digest. The old authorization cannot be reactivated; any issued lease is stale under the new generation. A new evaluation must create a new authorization ID and activation_id under a fresh generation after complete reconciliation.

## 7. Unknown outcomes, restart and recovery

- If readiness evaluation response is lost, query the same readiness_authorization_id. Do not issue a second authorization until the original state is known.
- If reservation response is lost, query the same activation_id and readiness_authorization_id. Do not reserve under a new identity.
- If DB projection preparation response is lost, query the same activation_id at the DB Gate-control boundary; do not assume the projection stayed closed or open.
- If external consumption/lease issuance response is lost, query the same activation_id and authorization identity. Do not issue a replacement lease under a new identity.
- If DB lease activation response is lost, query the same lease_id/activation_id and verify the exact projection digest before any ingress enablement.
- If ingress-enable response is lost, query the same activation_id and exact target. Do not assume ingress is open or closed from a stale cache.
- If the Gate or authoritative execution boundary cannot prove whether authorization was consumed, admission fails closed and the state becomes BLOCKED until independently reconciled.
- Restart/failover must preserve authorization, reservation, external consumption, lease issuance, DB activation and invalidation history outside the Product DB restore domain; local DB projection restoration never restores Gate authority.
- A restored Product DB, cached READY state, prior authorization or old release manifest cannot recreate readiness.
- New revocation/head/trust/restore events invalidate old authorization even if the old authorization signature remains cryptographically valid.

## 8. Explicit separation from rollout and Feature Flag

B9 readiness is a technical gate for a specific target and evidence state. It does not constitute:
- approval to deploy a release;
- approval to restore Staging or Production;
- approval to perform D4 privilege revocation;
- approval to generate or provision real keys/secrets;
- approval to enable CATALOG_SIGNED_PRODUCT_CREATE_ENABLED;
- approval to expose signed Product creation to users.

Phase J remains a separate independent security/owner decision for the exact release and environment. The Feature Flag remains OFF until that separate explicit authorization and change procedure are completed.

## 9. Mandatory isolated acceptance tests

Before B9 closure, isolated tests must prove:

1. ADVANCEMENT_COMPLETE can be produced only with exact journal/checkpoint/Registry and both Witness PREPARED/COMMITTED evidence.
2. ADVANCEMENT_COMPLETE alone leaves the Recovery Gate CLOSED/RECONCILING and does not authorize admission.
3. Local projection completion and signer-disablement are separately verified before applicable readiness.
4. RESTORE_EVIDENCE_VERIFIED alone does not issue or consume readiness.
5. Readiness authorization binds exact target, restore generation/marker, candidate release, authority/gate generation, trust epoch/manifest sequence, latest head and evidence digest.
6. Missing/changed binding, stale trust/head, changed release or changed restore target rejects issuance/consumption.
7. Readiness authorization is reserved once for one immutable activation_id; replay, changed semantics, changed target or stale generation is rejected.
8. The receipt-driven cross-domain sequence (reservation, DB projection preparation, external consumption/lease issuance, DB lease activation, external ingress enablement) survives crash/retry at every boundary without a partial state admitting traffic.
9. Lost responses at every step reconcile by the original immutable IDs; unknown state remains fail-closed and retries never create a second activation.
10. New revocation, head/trust transition, restore, target change, fencing anomaly or policy change invalidates prior readiness and closes admission.
11. Product DB restore cannot recreate a prior READY/ACTIVATION_PENDING/LEASE_ISSUED/ADMISSION_AUTHORIZED/INGRESS_ENABLED state or roll back the externally authoritative Gate generation.
12. A stale but correctly signed lease presented to a restored/old database target is rejected because the execution boundary proves the exact live target and current non-restored Gate trust/generation; a target identifier copied in the DB backup is insufficient.
13. Direct database-function invocation and every other execution path enforce the same consumed authorization, active lease and gate generation; application Runtime cannot invoke the Gate-only execution capability.
14. READY, ACTIVATION_PENDING, LEASE_ISSUED and ADMISSION_AUTHORIZED do not enable external ingress; INGRESS_ENABLED is limited to the exact bound target/generation and requires a verified DB activation receipt.
15. Phase J rollout approval and Feature Flag remain separate; no protocol or readiness test enables the Feature Flag.
16. Audit records reservation, projection preparation, consumption, lease issuance, DB activation, ingress enablement, invalidation and all exact bindings without exposing secrets or sensitive payloads.

## 10. PB-07 closure criteria

PB-07 can be considered design-complete only after independent review confirms:

- protocol completion, local projection, restore evidence, readiness issuance, readiness consumption and rollout approval are separate states/evidence;
- readiness authorization fields bind every target, restore, release, authority, trust, head, Witness and evidence identity required by PB-01/PB-04/PB-05;
- one-time authorization reservation/consumption, durable lookup, lost-response reconciliation and replay rejection are explicit;
- the cross-domain activation sequence is receipt-driven and cannot imply distributed atomicity;
- Gate lease identity, trust bootstrap, target binding and restore-safe anti-rollback are independently verifiable;
- every invalidation trigger closes admission and prevents reuse of old authorization;
- READY, ACTIVATION_PENDING, LEASE_ISSUED, ADMISSION_AUTHORIZED and INGRESS_ENABLED are distinct; external ingress remains closed until a DB activation receipt is verified and the enablement receipt is durable;
- direct database-function callers are included in the authoritative enforcement boundary;
- Feature Flag and Phase J rollout remain independent;
- acceptance tests map to the contract and independent review confirms no conflict with DM-108/109/110/113/114/116.

**Current disposition:** proposed provider-neutral design draft only. PB-07, Phase B and B9 remain OPEN pending independent review and cross-contract reconciliation. This does not authorize implementation or rollout.

## 11. Explicit non-authorization

No code, schema, SQL, migration, role/grant, provider, algorithm, credential, key/secret, infrastructure, Staging/Production access, restore, D4, deployment or Feature Flag action is authorized by this document.

CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0 MUST remain OFF. B9 remains OPEN.
