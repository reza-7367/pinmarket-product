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
5. **INGRESS_ADMISSION_AUTHORIZED:** the one-time readiness authorization has been consumed by the authoritative ingress/execution boundary, which may admit only the exact bound target and gate generation.
6. **ROLLOUT_APPROVED:** the separate Phase J owner/security/DBA decision authorizing a particular release/environment and any separately controlled Feature Flag or deployment action.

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
| READY | All applicable evidence passed and one exact unused readiness authorization has been issued | Denied until consumption |
| ADMISSION_AUTHORIZED | Exact readiness authorization has been atomically consumed by the authoritative boundary | Allowed only for the exact bound target and gate generation |
| BLOCKED | Any evidence, trust, freshness, fencing or policy invariant is uncertain/failed | Denied |

The READY state is not an open gate. Only the transition to ADMISSION_AUTHORIZED permits admission, and even then only at the authoritative execution boundary for the exact target/generation. The application Feature Flag remains an independent control and MUST remain OFF until separate explicit rollout authorization.

### 4.3 Allowed readiness transitions

- RECONCILING → READY: only after all applicable evidence, current trust/head checks, exact target/release binding and readiness policy pass; the Gate issues a one-time authorization.
- READY → ADMISSION_AUTHORIZED: only after the authoritative boundary atomically consumes the exact unused authorization and verifies every binding against current state.
- READY → CLOSED: explicit invalidation, new safety event, authorization superseded or controlled close.
- ADMISSION_AUTHORIZED → CLOSED: new revocation, restore, target/release/head/trust/generation change, policy invalidation or administrative safety close.
- Any state → BLOCKED: unknown outcome, conflicting evidence, stale generation, trust failure, missing proof, replay or inability to establish current state.
- BLOCKED → CLOSED: authenticated audited recovery with a new gate generation; it does not issue or consume readiness by itself.

No transition is inferred from protocol COMPLETE. No operator can set READY or ADMISSION_AUTHORIZED by changing Product DB state.

## 5. Readiness issuance operation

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

### 5.2 consume_readiness_authorization

**Caller:** the authoritative admission/execution boundary identified under PB-01, not an application-only HTTP router.

**Input:** readiness_authorization_id, one-time consumption identity and exact target/generation binding.

**Preconditions:** authorization exists, is unused and not invalidated; all bound values match current independently authoritative gate state; no newer revocation, restore, trust/head transition or gate generation has superseded it.

**Atomic effect:** mark the authorization consumed exactly once and bind ADMISSION_AUTHORIZED to the exact target and gate generation. Issue a fresh generation-bound GateAdmissionLease (or equivalent authenticated capability) that the signed-command database execution boundary validates for every invocation, including direct SQL callers. The lease is not the readiness authorization and cannot survive a gate-generation change.

**Result:** durable consumption receipt binding authorization ID, consumption identity, exact target/generation and evidence digest, plus the new gate_lease_id and its exact binding digest.

The proposed PB-01 candidate is a two-layer fence: a Gate-controlled external database ingress path with no Runtime bypass, plus a generation-bound lease checked inside the sole Runtime-executable database function under an L0 admission barrier before the existing L1–L6 lock order. The Gate's trust pin, lease authentication, ingress controller and database projection remain subject to independent review and later qualification. Until the mechanism is proven, no real ingress can be considered gated.

### 5.3 get_readiness_authorization

Authenticated lookup by readiness_authorization_id returns the exact immutable request, authorization state, binding tuple, issuance receipt, consumption receipt or invalidation receipt. Unauthenticated 404, stale cache or Product DB state is not proof of absence or non-consumption.

## 6. Invalidation and freshness rules

The Gate invalidates unused authorization and closes admission when any of the following occurs:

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

Invalidation is monotonic and durable. It records the old authorization ID, cause, prior/new gate generation, affected target and evidence digest. The old authorization cannot be reactivated. A new evaluation must create a new authorization ID under a fresh generation after complete reconciliation.

## 7. Unknown outcomes, restart and recovery

- If issuance response is lost, query the same readiness_authorization_id. Do not issue a second authorization until the original state is known.
- If consumption response is lost, query the same authorization/consumption identity. Do not retry with a new identity or assume the gate remains closed.
- If the Gate or authoritative execution boundary cannot prove whether authorization was consumed, admission fails closed and the state becomes BLOCKED until independently reconciled.
- Restart/failover must preserve authorization, consumption and invalidation history outside the Product DB restore domain.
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
7. One-time authorization can be consumed once; replay, changed target or stale generation is rejected.
8. Lost issuance and consumption responses reconcile by original IDs; unknown state remains fail-closed.
9. New revocation, head/trust transition, restore, fencing anomaly or policy change invalidates prior readiness and closes admission.
10. Product DB restore cannot recreate a prior READY/ADMISSION_AUTHORIZED state.
11. Direct database-function invocation and every other execution path enforce the same consumed authorization and gate generation.
12. READY does not admit traffic before consumption; ADMISSION_AUTHORIZED is limited to the exact bound target/generation.
13. Phase J rollout approval and Feature Flag remain separate; no protocol or readiness test enables the Feature Flag.
14. Audit records issuance, consumption, invalidation and all exact bindings without exposing secrets or sensitive payloads.

## 10. PB-07 closure criteria

PB-07 can be considered design-complete only after independent review confirms:

- protocol completion, local projection, restore evidence, readiness issuance, readiness consumption and rollout approval are separate states/evidence;
- readiness authorization fields bind every target, restore, release, authority, trust, head, Witness and evidence identity required by PB-01/PB-04/PB-05;
- one-time issuance/consumption, durable lookup, lost-response reconciliation and replay rejection are explicit;
- every invalidation trigger closes admission and prevents reuse of old authorization;
- READY cannot be confused with consumed admission authorization;
- direct database-function callers are included in the authoritative enforcement boundary;
- Feature Flag and Phase J rollout remain independent;
- acceptance tests map to the contract and independent review confirms no conflict with DM-108/109/110/113/114/116.

**Current disposition:** proposed provider-neutral design draft only. PB-07, Phase B and B9 remain OPEN pending independent review and cross-contract reconciliation. This does not authorize implementation or rollout.

## 11. Explicit non-authorization

No code, schema, SQL, migration, role/grant, provider, algorithm, credential, key/secret, infrastructure, Staging/Production access, restore, D4, deployment or Feature Flag action is authorized by this document.

CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0 MUST remain OFF. B9 remains OPEN.
