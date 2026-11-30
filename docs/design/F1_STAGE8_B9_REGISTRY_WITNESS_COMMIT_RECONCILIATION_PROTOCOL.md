# F1 Stage 8 — DM-113 Approved Contract: Registry/Witness Commit, Retry and Reconciliation Protocol

**Status:** APPROVED ARCHITECTURE CONTRACT — owner approval recorded 2026-11-30. Implementation remains separately gated.  
**Scope:** Detailed protocol for the approved DM-112 Option C direction. This document does not authorize implementation or operations.

## 1. Purpose and governing invariants

DM-111 and DM-112 establish an independently witnessed, monotonic Registry under the hybrid Option C topology. DM-108/109/110 remain binding. This proposal defines how a single logical checkpoint advancement should behave across independently administered Registry and Witness systems when there is no distributed atomic transaction.

The protocol MUST preserve:
- monotonic authority/generation/trust epoch/manifest sequence and checkpoint sequence;
- exact binding among authority ID, journal generation, previous head, candidate head, trust state and operation identity;
- independent durable evidence for every accepted Registry advancement;
- idempotent retries and deterministic handling of duplicate or conflicting requests;
- no success acknowledgement before independent witness COMMITTED evidence is durable;
- fail-closed behavior whenever commit status or latest head cannot be established;
- separation of duties and the DM-111 no-self-bootstrap rule.

A successful Registry write alone is not a completed, externally acknowledged advancement.

## 2. Logical operation identity and immutable request

Each attempted advancement has a stable globally unique `advancement_id` generated before the first cross-system call. Every retry reuses it unchanged.

The immutable request binds at least:
- authority_id and authority_generation;
- journal_generation;
- trust_epoch and manifest_sequence;
- expected_previous_checkpoint_sequence and expected_previous_checkpoint_digest;
- candidate_checkpoint_sequence and candidate_checkpoint_digest;
- candidate journal head sequence and digest;
- canonical request digest and protocol version;
- signing-key identity/purpose references (never private key material).

Same advancement_id + same canonical request is an idempotent retry. Same advancement_id + different request is a permanent conflict and MUST fail closed. An advancement_id cannot be reused across authorities or generations.

## 3. Proposed state machine

The protocol has three durable evidence states, not one distributed transaction:

1. **PREPARED (Witness):** Witness validates the immutable request and writes a durable, append-only PREPARED receipt. It binds the exact previous and candidate heads and advancement_id. It does not claim Registry commit.
2. **REGISTRY_COMMITTED (Registry):** Registry performs an atomic compare-and-set (CAS): current head must equal the request's expected previous head, and candidate sequence/generation/trust values must be valid and monotonic. The Registry stores the advancement_id and canonical request digest with the committed head and returns a durable, verifiable commit receipt.
3. **COMMITTED (Witness):** Witness independently verifies the Registry receipt against its PREPARED record, then writes a durable, append-only COMMITTED receipt binding the exact Registry receipt and candidate head.

Only after all three durable records exist and are independently verifiable may the caller receive final success. PREPARED is not success. REGISTRY_COMMITTED without Witness COMMITTED is not final success.

A Witness ABORTED state is intentionally not part of the initial proposal: deciding that an uncertain Registry operation did not commit is safety-critical. No timeout or elapsed period alone may produce an abort.

## 4. Single-flight ordering per authority generation

To avoid a later advancement overtaking an unacknowledged one, recommend at most one unresolved advancement per authority generation.

Until an advancement reaches Witness COMMITTED or is reconciled under a separately specified, evidence-backed terminal procedure:
- no later checkpoint advancement may be accepted for that authority generation;
- revocation ingress remains quiesced where the operation is part of the revocation completion path;
- a different candidate head cannot replace the unresolved candidate;
- operators cannot manually clear the pending marker or lower the Registry head.

This deliberately favors safety over write availability. Parallelism across distinct authority generations is not implied.

## 5. Crash, timeout and retry behavior

| Failure point | Durable evidence may exist | Required retry/recovery behavior | Success? |
|---|---|---|---|
| Before PREPARED write | None | Retry same advancement_id/request | No |
| PREPARED write succeeds but response is lost | Witness PREPARED | Query Witness by advancement_id; verify exact request; continue idempotently | No |
| PREPARED exists; Registry CAS not attempted | Witness PREPARED | Retry Registry CAS with same request | No |
| Registry CAS rejects expected head | PREPARED only, Registry proves no matching commit | Stop; reconcile current head and candidate chain; never silently rewrite request | No |
| Registry CAS commits but response is lost | Registry commit may exist | Query Registry by advancement_id and request digest; verify exact committed receipt; do not issue a new advancement_id | No, until Witness COMMITTED |
| Registry commits; Witness COMMITTED write fails | PREPARED + Registry commit | Keep gate closed; retry Witness finalization idempotently using the exact Registry receipt | No |
| Witness COMMITTED persists but response is lost | All three records may exist | Query Witness; verify exact receipt; return same final result | Yes, after verification |
| Witness unavailable after Registry commit | PREPARED + Registry commit | Keep unresolved; block later advances; recover Witness and reconcile | No |
| Registry unavailable and commit outcome unknown | PREPARED; Registry outcome uncertain | Do not infer failure; do not abort; keep gate closed until Registry state is independently resolved | No |
| Conflicting receipt/head or inconsistent generation | Contradictory evidence | Quarantine; preserve evidence; fail closed; invoke incident/recovery procedure | No |

No retry may create a second logical advancement. Retry safety depends on durable lookup by advancement_id at both systems.

## 6. Reconciliation algorithm

A recovery coordinator with read/verification capability, but no authority to forge either system's evidence, should:

1. Load the immutable request and Witness PREPARED receipt by advancement_id.
2. Verify canonical request digest, authority/generation, trust epoch, manifest sequence and exact previous/candidate heads.
3. Query Registry independently for the advancement_id and current head.
4. If Registry confirms the exact commit, verify its durable receipt and continue Witness finalization.
5. If Registry proves the operation did not commit and current head still equals the expected previous head, retry the exact CAS request; do not mutate its payload.
6. If Registry state is unavailable, ambiguous, forked, or has advanced inconsistently, stop and keep the gate closed.
7. If Witness already has a matching COMMITTED receipt, verify it against Registry and return the original result.
8. If Witness and Registry disagree, quarantine; neither side may overwrite the other's evidence.

A coordinator must not manufacture a missing PREPARED/COMMITTED receipt, reset sequence numbers, choose a convenient head, or reconstruct the Registry's latest state from the journal or backup under examination.

## 7. Revocation completion integration

For a revocation, the existing DM-108/DM-110 order remains authoritative:
- quiesce signed-command ingress and drain/fence in-flight transactions;
- append the immutable revocation event to the independent journal and obtain durable acknowledgement;
- produce and verify a checkpoint for the exact journal head;
- complete the Registry/Witness advancement protocol above;
- only after the durable journal acknowledgement, Registry commit and Witness COMMITTED receipt are all verified may the revocation be reported complete and the local one-way REVOKED projection be applied;
- any failure leaves ingress quiesced and requires idempotent reconciliation.

This proposal does not permit local projection or a successful API response to substitute for the independent receipts.

## 8. Security and operational boundaries

- Registry CAS must be linearizable for a given authority generation, or an equivalent mechanism must prove a single monotonic winner.
- Witness PREPARED and COMMITTED records must be append-only and independently durable; read-after-write verification is required.
- Registry receipts must be bound to the exact advancement_id, request digest, previous head and candidate head.
- The recovery coordinator cannot administer witness trust, sign Registry receipts, alter journal history, or bypass the Recovery Gate.
- Runtime, Product signer and Django workers cannot write Registry/Witness state.
- A stale but correctly signed receipt is insufficient: current trust manifest and independently discovered latest head must be checked.
- No numeric witness count/quorum, provider, storage/region, algorithm, RTO/RPO, SLO or named operator is selected here.

## 9. Mandatory acceptance tests before implementation approval

1. Crash before/after every durable write and every response boundary.
2. Lost PREPARED, Registry and COMMITTED responses followed by same-ID retries.
3. Same advancement_id with changed payload rejected.
4. Concurrent identical requests produce one logical advancement and one final receipt chain.
5. Concurrent different candidates from the same previous head: at most one CAS wins; loser cannot be silently rewritten.
6. A second advancement is blocked while the first remains unresolved.
7. Registry commit with Witness unavailable never returns final success.
8. Registry unavailable with unknown commit outcome never triggers abort or new advancement_id.
9. Coordinator restart reconciles the exact original request.
10. Witness COMMITTED with mismatched Registry receipt is rejected.
11. Registry head rollback, fork, sequence gap, generation/trust rollback or stale manifest fails closed.
12. Old Registry backup plus newer Witness evidence cannot authorize rollback.
13. Old Witness backup plus newer Registry state cannot self-bootstrap or authorize readiness.
14. Total continuity-evidence loss does not fall back to journal/old backup.
15. Revocation remains incomplete until all DM-108/DM-110 conditions and Witness COMMITTED receipt hold.
16. Separation-of-duties tests prove no single Product/Runtime/signer identity can alter both sides or bypass the gate.
17. Audit/log redaction and retention tests prove no private key material or sensitive payload leakage and no automatic deletion.

## 10. Owner-approved resolution of architecture decisions

The following choices are binding architecture decisions for DM-113. They resolve the design-level open items; they do not select a vendor or authorize implementation.

### 10.1 Witness count and acceptance rule — TWO-OF-TWO

- Phase 1 requires **two independently administered Witness domains**.
- Both Witnesses must durably record PREPARED before the Registry CAS is attempted.
- After the Registry commits, both Witnesses must independently verify the same Registry commit receipt and durably record COMMITTED.
- Final success requires the exact matching PREPARED and COMMITTED evidence from **both of the two Witnesses**. There is no 1-of-2 fallback, majority fallback, degraded success or automatic substitution.
- If either Witness is unavailable, contradictory, rolled back or cannot prove the exact operation, the advancement remains unresolved and the Recovery Gate stays closed for the affected authority generation.
- This is an intentional safety-over-availability choice. It is not a Byzantine consensus protocol; trust comes from independently administered failure domains, separation of duties, authenticated evidence and fail-closed behavior. A future change to witness count or acceptance rule requires a new explicit owner decision and threat model.

### 10.2 Stable lookup and canonical request

- Registry and each Witness MUST support authenticated, durable lookup by advancement_id, including the exact canonical request digest and terminal/non-terminal evidence state.
- Request and receipt data MUST use a versioned deterministic canonical serialization with domain-separated digests/signatures. The exact encoding library and cryptographic suite are implementation selections subject to security review; no bespoke algorithm is permitted.
- Unknown protocol versions, non-canonical encodings, unsupported algorithms, ambiguous fields or signature-purpose mismatch fail closed.

### 10.3 Registry consistency and durable acknowledgement

- Registry advancement MUST provide linearizable compare-and-set per authority generation. A provider or storage system that cannot document and demonstrate this property is ineligible.
- Registry commit acknowledgement is valid only after durable commit and authenticated read-after-write verification of the exact advancement_id, request digest, predecessor and candidate head.
- Each Witness must provide append-only durable PREPARED/COMMITTED evidence and authenticated read-after-write verification. A mere successful API response without durable evidence is insufficient.
- No cross-system atomicity is assumed. The two-Witness protocol is a sequence of independently durable steps.

### 10.4 Permanent loss and unresolved operations

- A committed Registry advancement without both Witness COMMITTED receipts is never promoted to success by timeout, operator assertion or reconstruction from the Registry alone.
- If a Witness is temporarily unavailable, retry the exact advancement_id and immutable request after service recovery.
- If a Witness is permanently lost, recover it only from independently verified evidence that proves its exact monotonic history. Do not fabricate, backdate or copy a COMMITTED receipt from the other Witness.
- If both Witnesses cannot be restored to a verifiable consistent state, the operation remains unresolved, the gate remains closed and the authority generation cannot resume signed-command readiness. Any replacement trust domain or emergency re-genesis requires a separate new-generation procedure under DM-109/DM-111, invalidation of prior-generation keys/commands and explicit approval. No silent witness replacement is allowed.

### 10.5 Terminal reconciliation rule

- A PREPARED operation may be treated as not committed only when the authoritative Registry provides independently verifiable proof that no matching advancement_id committed, its head remains exactly at the expected predecessor, and neither Witness has a conflicting COMMITTED receipt.
- An unknown Registry outcome is not a negative result. If Registry is unavailable or evidence is incomplete, remain pending and fail closed.
- Once Registry commit is proven, the operation can only complete through both Witness COMMITTED receipts; it cannot be aborted or replaced with another advancement_id.
- Conflicting heads, duplicate sequence with different digest, receipt disagreement, generation mismatch or missing predecessor evidence trigger quarantine and incident handling.

### 10.6 Coordinator and separation of duties

- Use a dedicated non-human reconciliation coordinator identity.
- It may submit/retry the same immutable advancement request and perform authenticated read/verification. It MUST NOT administer Registry storage, Witness trust/retention, Root trust, journal history, signing keys or Recovery Gate policy.
- Registry and Witness administration remain separate; no shared privileged identity or credential may administer both.
- Product Runtime, Django workers, Product signer and journal writer remain unable to mutate Registry or Witness state.
- Monitoring must alert on unresolved age, retry volume, unavailable Witness, Registry CAS conflict, receipt mismatch and gate-closed state. Numeric thresholds, SLO/RTO/RPO and named on-call operators are operational rollout gates to be derived from measured service characteristics, not guessed here.

### 10.7 Architecture closure versus implementation gates

The architecture-level protocol choices above are now closed by owner approval. Provider, cloud account, storage technology, geography, concrete serialization/cryptographic suite, coordinator deployment, operational SLO/RTO/RPO, named operators and recovery rehearsal evidence remain implementation/operational qualification gates. They do not reopen the approved safety invariants and must not be silently selected by implementation teams.

## 11. Status and authorization

**DM-113 APPROVED BY OWNER — binding architecture contract.** DM-111 and DM-112 remain approved. DM-108/109/110 remain binding. B9 remains OPEN.

This proposal does not authorize code, schema, SQL, migration, roles/grants, key or secret generation/provisioning, provider selection, infrastructure provisioning, deployment, restore, D4 or Feature Flag changes. Keep `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.


## 12. Approval record

The owner explicitly delegated approval and closure of the DM-113 architecture decisions to the architecture lead on 2026-11-30. The conservative two-of-two witness rule and fail-closed unresolved-operation policy above are recorded as approved decisions. This approval does not authorize implementation, provider selection, key/secret operations, deployment, restore, D4 or Feature Flag changes. Keep `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.


## 13. DM-115 Witness independence requirements

The two Witnesses are not considered independent merely because they are separate services, accounts or regions. DM-115 requires distinct administrative and infrastructure control planes, separate identity/security administration, privileged credentials, storage/backup/restore, cryptographic identities and audit evidence; distinct physical/region disaster domains; and a third independent Registry/Recovery Gate administration/recovery domain. Common dependencies must be inventoried and must not permit one actor/control plane to alter both Witness histories. No 1-of-2 fallback is permitted. See binding contract `docs/design/F1_STAGE8_B9_WITNESS_INDEPENDENCE_AND_COMMON_MODE_FAILURE_CONTRACT.md`.
