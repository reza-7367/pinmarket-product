# F1 Stage 8 — B9 Phase B Journal Append and Checkpoint Interfaces

**Status:** Phase B design supplement — proposed, provider-neutral, not independently approved.  
**Parent:** DM-108, DM-109, DM-110, DM-113 and DM-116.  
**Review finding:** PB-02.  
**Scope:** logical append, durable lookup, head discovery, checkpoint construction/signing/verification and failure reconciliation contracts.  
**Not authorized:** implementation, code, SQL/schema/migrations, roles/grants, cryptographic/provider selection, credentials/keys/secrets, infrastructure, Staging/Production access, restore, D4, deployment or Feature Flag changes.  
**Feature flag:** `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0` — MUST remain OFF.

## 1. Source-of-truth and invariants

The independent Revocation Authority journal is the source of truth for accepted revocation events. The Product DB and its key-audit projection are not authoritative for revocation history or freshness.

This supplement decomposes DM-108 §§3–7 and DM-110 §§1–6. The following invariants are binding:

- Journal events are canonical, immutable, append-only and strictly contiguous within one journal generation.
- The authority, not the caller, assigns event sequence and predecessor head.
- A stable caller-generated `event_id` is created before the first append attempt and reused for every retry.
- Same `event_id` plus same canonical semantic content is idempotent; same ID with different content is a permanent conflict.
- Every successful append acknowledgement requires durable commit and authenticated read-after-write verification.
- A journal hash chain does not prove that its suffix is complete or latest. Freshness requires the independent monotonic Registry/Recovery Gate state and DM-113 Registry/Witness protocol.
- Checkpoints describe one exact, already committed contiguous journal head. The snapshot signer cannot rewrite the journal or administer Registry/Witness/Gate state.
- A valid signature or timestamp alone is not proof of freshness.
- Uncertainty, fork, gap, stale state or loss of independent verification fails closed.

## 2. Journal event identity and request

The immutable append request is prepared before the first call and contains:

| Field | Contract |
|---|---|
| `protocol_version` | Explicit supported protocol version |
| `event_id` | Caller-generated globally unique immutable identifier |
| `authority_id` | Exact immutable authority |
| `authority_generation` | Exact current authority generation |
| `journal_generation` | Exact journal lineage |
| `event_type` | Strict allow-list; Phase 1 revocation uses KEY_REVOKED |
| `key_id` | Exact immutable Product key identity for KEY_REVOKED |
| `reason_code` | Controlled non-secret classification |
| `incident_reference` | Non-secret incident/change reference |
| `actor_reference` | Authenticated initiating principal |
| `approval_evidence_refs` | References to required approver/observer evidence |
| `canonical_payload_digest` | Digest of the canonical semantic event payload |
| `canonical_request_digest` | Digest binding all immutable caller-controlled fields |

The caller MUST NOT supply or choose `event_sequence`, `previous_event_digest`, the resulting journal head or authority receipt. Those are assigned by the journal's serialized commit boundary.

The request excludes private seeds, secret shares, credentials, signatures of Product commands, raw signed envelopes and unnecessary sensitive command payloads. The exact canonical encoding and cryptographic suite remain separate reviewed implementation selections.

## 3. Logical Journal API

### 3.1 `append_event`

**Caller:** authorized revocation coordinator through the journal-writer boundary.  
**Input:** immutable append request, authenticated caller context and required approval evidence references.  
**Preconditions:**
- authority/generation/journal lineage are current and accepted;
- event type and target key identity are valid;
- actor and required approvals are authenticated and authorized;
- caller has no ability to choose sequence or predecessor;
- the Recovery Gate has provided and the coordinator has verified the quiescence receipt required by DM-108 for this revocation operation.

**Atomic effect:** serialize append for the authority/journal generation; validate event_id uniqueness, current head, expected lineage and canonical request; assign the next contiguous sequence and exact predecessor digest; append immutable event and durable commit receipt as one journal-domain transaction.

**Success result:** only after durable commit and authenticated read-after-write verification, return an immutable receipt binding:
- receipt_id and issuer/journal identity;
- authority_id, authority_generation and journal_generation;
- event_id and canonical_request_digest;
- assigned event_sequence;
- previous_event_digest and event_digest;
- resulting head sequence and digest;
- durable commit reference and protocol version;
- authenticated issuer/receipt verification metadata.

The caller cannot edit an accepted event or receipt. No update/delete/truncate operation exists in the logical interface.

**Idempotency:** same event_id and same canonical request digest returns the original event and receipt. Same event_id with a different digest is permanent IDEMPOTENCY_CONFLICT. Concurrent duplicate requests yield exactly one logical event and the same durable receipt identity.

**Unknown outcome:** a timeout or lost response after submission is not evidence of failure. The caller queries by the original event_id; it must not create a new ID for the same logical revocation.

### 3.2 `get_event_by_id`

**Caller:** authorized coordinator/auditor.  
**Input:** authority_id, authority_generation, journal_generation and event_id.  
**Result:** authenticated exact event, canonical request digest, assigned sequence, predecessor, event digest and durable receipt; or an authenticated, generation-bound absence result.

An unauthenticated 404, empty cache result, timeout or unavailable journal is not proof of absence. If lookup is unavailable, retain the operation as OUTCOME_UNKNOWN and keep ingress closed.

### 3.3 `get_journal_head`

**Caller:** authorized coordinator/verifier.  
**Input:** authority_id, authority_generation and journal_generation.  
**Result:** authenticated current committed head with highest contiguous sequence, head digest, accepted trust epoch/manifest sequence reference and proof/reference to the journal lineage.

This operation reports the journal's head only. It does not independently establish that this head is globally latest. The verifier MUST compare it with the separately administered monotonic Registry/Recovery Gate state and the DM-113 evidence.

A stale replica, cache, Product DB copy or restored backup cannot answer as the authoritative current head.

### 3.4 `verify_journal_range`

**Caller:** independent verifier/reconciliation coordinator.  
**Input:** authority/generation/journal_generation, trusted anchor or verified checkpoint, requested inclusive sequence range and expected terminal head.  
**Result:** verifiable evidence that every event in the range is present exactly once, sequence-contiguous, canonically encoded, predecessor-linked and terminates at the exact expected digest.

The proof must establish completeness for the requested range, not merely return a list of events. A range with a gap, duplicate, fork, malformed event, changed payload or wrong terminal digest fails closed. The concrete proof format is an implementation selection; the logical completeness requirement is not optional.

## 4. Checkpoint identity and construction

A checkpoint is created only for an exact committed journal head. Its immutable identity binds:

- checkpoint format/protocol version;
- checkpoint_id;
- authority_id and authority_generation;
- journal_generation;
- exact highest contiguous journal sequence and head digest;
- previous checkpoint sequence and digest;
- trust_epoch and manifest_sequence;
- trust-manifest digest;
- snapshot-signing key ID and purpose;
- canonical checkpoint digest and signature-envelope metadata.

The authority assigns checkpoint sequence and checkpoint identity under the checkpoint lifecycle boundary; callers cannot claim an arbitrary later sequence or substitute a different head. The checkpoint signer may read committed journal state and sign the permitted checkpoint representation only. It cannot append/rewrite events, administer Root/ERA trust, mutate Registry/Witness state or issue Product commands.

### 4.1 `prepare_checkpoint`

**Caller:** authorized checkpoint coordinator.  
**Input:** authority/generation/journal_generation, exact committed head sequence/digest, stable checkpoint_id, exact previous accepted checkpoint sequence/digest and current trust epoch/manifest sequence.  
**Preconditions:**
- the exact journal head exists and is durably committed;
- range/chain verification reaches that exact head;
- trust manifest and snapshot-signing key purpose/status are currently accepted;
- the supplied predecessor equals the independently discovered current accepted checkpoint predecessor.

**Effect:** create an immutable unsigned checkpoint payload for the exact head. The payload cannot be edited after identity/digest is fixed.

**Result:** checkpoint identity, canonical digest, exact head binding and a durable preparation reference. If the same checkpoint_id is retried with the same content, return the same result. Same ID with changed head, trust state or predecessor is a permanent conflict.

### 4.2 `sign_checkpoint`

**Caller:** dedicated authority snapshot signer only.  
**Input:** immutable prepared checkpoint digest and key-purpose reference.  
**Effect:** sign only the exact canonical checkpoint digest under the currently authorized snapshot-signing key and accepted manifest.  
**Result:** signature envelope containing signer key ID, algorithm identifier, purpose, signature bytes and signer receipt reference.

The signer must reject altered payload, unsupported protocol/algorithm, wrong key purpose, retired/revoked key, stale trust manifest and a checkpoint whose journal head is not committed. Private key material is never returned or logged. The cryptographic implementation and key custody remain unselected.

### 4.3 `verify_checkpoint`

**Caller:** independent verifier/coordinator.  
**Input:** checkpoint payload, signature envelope, current root-pinned trust manifest, authority identity and expected journal lineage.  
**Result:** authenticated signature/purpose validity, exact checkpoint/head binding, predecessor linkage, key lifecycle validity and canonical digest verification.

A successful result proves authenticity and internal consistency only. It does not prove that the checkpoint is the latest accepted checkpoint.

### 4.4 `get_checkpoint_by_id`

**Caller:** authorized coordinator/verifier.  
**Input:** authority/generation and checkpoint_id.  
**Result:** authenticated exact checkpoint payload, signature envelope, canonical digest, journal-head binding and publication/advancement state.

Lost preparation/signing responses are reconciled by this stable identity. Conflicting content for an existing checkpoint_id is quarantined.

## 5. Registry/Witness handoff

After a checkpoint is independently verified, the coordinator creates the immutable DM-113 advancement request using:
- exact checkpoint candidate sequence/digest;
- exact journal head sequence/digest;
- exact previously accepted checkpoint sequence/digest;
- authority/generation/journal lineage;
- trust epoch/manifest sequence;
- stable advancement_id and canonical request digest.

The Registry/Witness protocol remains authoritative for monotonic acceptance:
1. both independent Witnesses durably PREPARE the exact request;
2. Registry performs linearizable CAS from the exact predecessor and durably verifies the candidate;
3. both Witnesses independently verify the same Registry receipt and durably COMMIT;
4. all five evidence facts and current trust/head freshness are independently verified.

Journal append or checkpoint signature success alone is not Registry acceptance and does not authorize local projection, revocation completion or gate reopening. No later advancement may overtake an unresolved advancement.

## 6. Transaction and durability boundaries

The journal append transaction owns only the journal event and its journal receipt. It does not include Product DB changes, checkpoint signing, Registry CAS or Witness writes.

Checkpoint preparation/signing is a separate immutable operation. Registry/Witness writes are separate independently durable operations under DM-113. No distributed transaction is assumed.

For every write:
- commit must precede success acknowledgement;
- authenticated read-after-write must verify exact ID, digest, predecessor and resulting head;
- a response lost after commit is an unknown outcome;
- retries reuse the same immutable identity and request;
- a conflicting response or uncertain latest head preserves evidence and fails closed.

The local Product REVOKED projection occurs only after the complete DM-110/DM-113 independent evidence sequence, not merely after journal append.

## 7. Error taxonomy

| Error | Meaning | Required behavior |
|---|---|---|
| INVALID_EVENT | Unsupported event type/version or malformed content | Reject before mutation |
| EVENT_ID_CONFLICT | Same event_id with different canonical request | Permanent conflict; audit/quarantine |
| AUTHENTICATION_FAILED | Initiator/issuer cannot be authenticated | Reject; gate remains closed |
| AUTHORIZATION_DENIED | Actor, approval or service identity lacks authority | Reject; audit |
| PREDECESSOR_MISMATCH | Journal head changed or expected lineage differs | Re-read current authoritative state; never rewrite request |
| SEQUENCE_GAP_OR_FORK | Contiguity or predecessor chain violated | Quarantine; preserve evidence |
| OUTCOME_UNKNOWN | Append/checkpoint write may have committed but response is missing | Lookup by original stable ID |
| DURABILITY_UNPROVEN | Write response exists without durable read-after-write proof | No success; verify/retry exact operation |
| STALE_TRUST | Manifest/key purpose/lifecycle state is not current | Reject; gate closed |
| CHECKPOINT_HEAD_MISMATCH | Checkpoint does not bind exact committed journal head | Reject; quarantine |
| REGISTRY_STALE_OR_CONFLICT | Independent Registry/Witness evidence does not accept candidate | Keep ingress closed; reconcile under DM-113 |
| UNAVAILABLE | Journal, signer, Registry or verifier unavailable | Fail closed; exact retry after recovery |

No timeout or transport error may be translated into success, event absence, checkpoint acceptance or automatic abort.

## 8. Minimum acceptance tests for PB-02

All tests use disposable isolated environments, synthetic authority identities and throw-away keys.

1. Same event_id/same request retried before and after lost response returns the original sequence and receipt.
2. Same event_id with changed key_id, reason or canonical content is rejected with no second event.
3. Concurrent distinct events receive unique contiguous sequences and exact predecessor links.
4. Concurrent duplicate event_id requests produce one logical event and one receipt identity.
5. Caller-supplied sequence/predecessor/head fields are rejected or ignored as non-authoritative input.
6. Journal write commit followed by lost response is recovered by authenticated lookup using the same event_id.
7. Unauthenticated absence, stale cache or unavailable journal is never treated as proof of non-commit.
8. Journal update/delete/truncate, sequence reuse, gap, duplicate ID, fork and predecessor mutation fail closed.
9. Range verification detects missing suffix, gap, duplicate, altered event and wrong terminal head.
10. Checkpoint preparation refuses an uncommitted or non-contiguous head.
11. Checkpoint signing refuses wrong purpose, stale/retired/revoked key, stale manifest and altered payload.
12. Same checkpoint_id/same digest is idempotent; same ID/different head or predecessor is a permanent conflict.
13. Valid signature over a stale checkpoint does not pass latest-head verification.
14. Registry rejects stale predecessor, rollback, fork and non-monotonic checkpoint; both Witnesses must PREPARE and COMMIT under DM-113.
15. Journal or signer unavailability never opens ingress or applies local REVOKED projection.
16. Audit records stable IDs, sequence/head and receipt references without secrets or raw sensitive payloads.

## 9. Phase B exit evidence for PB-02

PB-02 may be considered design-complete only when:
- the journal append API, immutable event receipt and authenticated lookup/absence semantics are reconciled with DM-108;
- contiguous sequence assignment, concurrency serialization and durable acknowledgement are unambiguous;
- head/range completeness verification is reconciled with DM-110's independent Registry freshness model;
- checkpoint identity, signer-purpose and trust-manifest binding are reconciled with DM-109/DM-114;
- Registry/Witness handoff is exact and consistent with DM-113;
- every unknown outcome and retry path has a stable ID and fail-closed result;
- independent design review confirms no conflict with DM-108…DM-115.

This supplement does not close PB-02 until that review is recorded.

## 10. Explicit non-authorization

This is a documentation-only logical interface proposal. It does not authorize implementation, provider/algorithm selection, credentials, keys/secrets, infrastructure, code, schema, SQL, migrations, roles/grants, Staging/Production access, restore, D4, deployment or Feature Flag changes.

B9 remains OPEN. `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0` MUST remain OFF.
