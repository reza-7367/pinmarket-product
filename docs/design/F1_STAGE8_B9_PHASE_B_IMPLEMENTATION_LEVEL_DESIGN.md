# F1 Stage 8 — B9 Phase B Implementation-Level Design

**Status:** PHASE-B DESIGN BASELINE — proposed, implementation-neutral  
**Parent decisions:** DM-108 through DM-116 and the approved contracts listed below  
**Scope:** logical data contracts, protocol interfaces, state transitions, transaction boundaries, retry/reconciliation semantics and acceptance-test mapping  
**Not authorized:** code changes, SQL/schema/migrations, roles/grants, key or secret generation, algorithm/provider selection, infrastructure, Staging/Production access, restore, D4, deployment or Feature Flag changes  
**Feature flag:** `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0` — MUST remain OFF.

> This document decomposes approved architecture into implementation-facing contracts. It does not select a cryptographic suite, canonical-serialization implementation, provider, storage product, deployment topology or named operator. Those remain separately reviewed gates. Where this document refines an existing contract, the existing approved DM-108…DM-116 invariants prevail.

## 1. Authority and source-of-truth map

This design is subordinate to, and must be read with:

- `F1_STAGE8_B9_FINAL_EXECUTION_READINESS_AND_ACCEPTANCE_PACKAGE.md` (DM-116; phase order and acceptance gates)
- `F1_STAGE8_B9_INDEPENDENT_REVOCATION_AUTHORITY_CONTRACT.md` (DM-108)
- `F1_STAGE8_B9_TRUST_BOOTSTRAP_AND_AUTHORITY_KEY_CUSTODY_CONTRACT.md` (DM-109)
- `F1_STAGE8_B9_JOURNAL_INTEGRITY_AND_FRESHNESS_CONTRACT.md` (DM-110)
- `F1_STAGE8_B9_RESTORE_REVOCATION_REHEARSAL.md`
- `F1_STAGE8_B9_REGISTRY_WITNESS_COMMIT_RECONCILIATION_PROTOCOL.md` (DM-113)
- `F1_STAGE8_B9_ROOT_TRUST_GOVERNANCE_AND_EMERGENCY_REANCHORING_CONTRACT.md` (DM-114)
- `F1_STAGE8_B9_WITNESS_INDEPENDENCE_AND_COMMON_MODE_FAILURE_CONTRACT.md` (DM-115)
- `F1_STAGE8_B9_PHASE_B_DESIGN_REVIEW_FINDINGS_v1.md` (2026-12-05 review; blocking Phase B completeness findings PB-01…PB-07)
- `F1_STAGE8_B9_PHASE_B_RECOVERY_GATE_AND_FENCING_INTERFACE_v1.md` (proposed PB-01 logical interface supplement; not yet independently approved or closed)
- `F1_STAGE8_B9_PHASE_B_JOURNAL_AND_CHECKPOINT_INTERFACES_v1.md` (proposed PB-02 logical interface supplement; not yet independently approved or closed)
- `F1_STAGE8_B9_PHASE_B_ROOT_ERA_TRUST_TRANSITION_INTERFACES_v1.md` (proposed PB-03 bootstrap, manifest, quorum, Root/ERA transition and atomic trust-store supplement; not yet independently approved or closed)
- `F1_STAGE8_B9_PHASE_B_REGISTRY_CONTINUITY_AND_RECOVERY_INTERFACES_v1.md` (proposed PB-04 continuity evidence, backup reconciliation, quarantine/rebuild and Witness-loss supplement; not yet independently approved or closed)
- `F1_STAGE8_B9_PHASE_B_LOCAL_REVOCATION_AND_RESTORE_EVIDENCE_INTERFACES_v1.md` (proposed PB-05 local projection, signer-disablement and target-bound restore-evidence supplement; not yet independently approved or closed)
- `F1_STAGE8_B9_PHASE_B_PRODUCT_COMMAND_AND_SIGNER_INTERFACES_v1.md` (proposed PB-06 command identity/replay, authorization, signer request/response and custody supplement; not yet independently approved or closed)
- `F1_STAGE8_B9_PHASE_B_PROTOCOL_COMPLETION_VS_GATE_READINESS_v1.md` (proposed PB-07 separation of protocol completion, restore evidence, one-time readiness, ingress authorization and rollout approval; not yet independently approved or closed)
- `F1_STAGE8_B9_PHASE_B_CROSS_CONTRACT_RECONCILIATION_v1.md` (internal consistency review of PB-01…PB-07 drafts; not an independent approval or Phase B closure)

The following identities are distinct and MUST NOT be conflated:

| Identifier | Meaning | Stability / uniqueness |
|---|---|---|
| `command_id` | Caller-generated identity of one Product command | Stable across the command's retries; UUIDv4 per DM-116 Phase E |
| `sign_request_id` | Identity of one exact request to the dedicated Product signer | Stable for retries of the same envelope; never reused with a different digest |
| `event_id` | Identity of one immutable authority-journal event | Globally unique within the authority history; never reused |
| `checkpoint_id` | Identity of one checkpoint over an exact journal head | Immutable; never reused for different content |
| `advancement_id` | Identity of one Registry/Witness advancement attempt | Created before first cross-domain call; stable for every retry |
| `receipt_id` | Identity of one durable PREPARED, Registry or COMMITTED evidence record | Issuer-scoped and immutable |
| `operation_id` | Identity of one Recovery Gate operation | Stable for the exact gate request and its retries; distinct from event/advancement IDs |
| `bootstrap_id` | Identity of one initial trust-bootstrap ceremony | Immutable; exact retry only |
| `transition_id` | Identity of one Root/manifest trust transition | Immutable; exact retry only |
| `era_authorization_id` | Identity of one scoped ERA emergency authorization | One transition/authority binding; never reusable |
| `recovery_id` | Identity of one Registry recovery/quarantine/rebuild operation | Stable for the exact recovery request |
| `projection_id` | Identity of one local key-revocation projection attempt | Bound to one external event and target |
| `restore_evidence_id` | Identity of one exact-target restore evidence bundle | Bound to target, marker/generation and candidate release |
| `readiness_authorization_id` | Identity of one one-time Recovery Gate readiness authorization | Bound to exact target/generation/evidence; never reusable |
| `consumption_id` | Identity of one attempt to consume a readiness authorization | Stable for the exact consume request; cannot change target binding |
| `gate_lease_id` | Identity of one generation-bound execution capability issued after readiness consumption | Bound to one target/release/gate_generation; stale after close/reopen |
| `authority_generation` | Monotonic authority lifecycle generation | Cannot be lowered or silently replaced |
| `journal_generation` | Identity of one journal history lineage | Cannot be inferred from a restored backup alone |
| `registry_generation` | Identity of the logical monotonic Registry history | Cannot be silently changed by backup restore/rebuild |
| `witness_history_generation` | Identity of one Witness's exact append-only history | Independent per Witness; exact history must be restored |
| `gate_generation` | Monotonic Recovery Gate/fencing generation | Never reused or decremented |
| `restore_generation` | Identity of one isolated restore attempt/target generation | Bound to one restore marker and target |

A `command_id` is not a `sign_request_id`, `event_id`, `advancement_id` or `operation_id`. A Product command may correlate to an authority event, but each subsystem retains its own stable operation identity. Generation fields identify different trust/history domains and must never be substituted for one another.

## 2. Logical data contracts

All structures below are logical field contracts, not a mandate to use a particular wire encoding. Before implementation, one deterministic, versioned, security-reviewed canonical serialization and approved cryptographic suite MUST be selected. No bespoke cryptography or ad-hoc canonicalization is permitted.

### 2.1 Authority identity

Every authority-owned record MUST bind:

- `protocol_version`: required supported protocol version.
- `authority_id`: immutable authority identifier.
- `authority_generation`: positive monotonic generation.
- `trust_epoch`: monotonic trust epoch accepted by the external Recovery Gate.
- `manifest_sequence`: monotonic sequence of the accepted trust manifest.
- `journal_generation`: immutable journal-lineage identifier.

Unknown versions, missing identity fields, duplicate fields, malformed values, unsupported algorithms or purpose mismatch MUST fail closed.

### 2.2 Journal event

An immutable event MUST contain at least:

- authority identity tuple from §2.1;
- `event_id`;
- contiguous `event_sequence`;
- `event_type` from a strict allow-list;
- `occurred_at` as audit metadata (not a freshness authority);
- `previous_event_digest` (absent only for the defined genesis event);
- canonical event-content digest;
- actor/initiator identity reference and authorization context reference;
- event-specific typed data.

For a revocation event, event-specific data MUST identify the exact immutable key identity being revoked, the authority/key purpose, the revocation reason classification and the incident/change reference. It MUST NOT contain private key material, secret shares, credentials or unnecessary raw command payloads.

The journal append operation MUST reject reuse of an event_id with different content, sequence gaps, predecessor mismatch and mutation of an existing event. A successful append response is valid only after the journal's required durable acknowledgement and authenticated read-after-write verification.

### 2.3 Checkpoint

A checkpoint MUST bind:

- authority identity tuple;
- `checkpoint_id`;
- checkpoint sequence;
- exact journal head sequence and digest;
- predecessor checkpoint sequence and digest;
- trust-manifest digest and key identity/purpose reference;
- canonical checkpoint digest;
- signature envelope metadata.

The signature envelope MUST identify the signer key ID, algorithm identifier, signature purpose and signature bytes. It MUST NOT embed private key material. The verifier MUST check key status/purpose against the currently accepted root-signed trust manifest and independently discovered monotonic state. A valid signature alone is not proof of freshness.

### 2.4 Immutable advancement request

The request is created once before the first Witness or Registry call. Required fields:

| Field | Contract |
|---|---|
| `protocol_version` | Required, explicitly supported |
| `advancement_id` | Stable globally unique operation identity |
| `authority_id`, `authority_generation` | Exact target authority and generation |
| `journal_generation` | Exact journal lineage |
| `trust_epoch`, `manifest_sequence` | Exact accepted trust state |
| `expected_previous_checkpoint_sequence` | Current predecessor sequence |
| `expected_previous_checkpoint_digest` | Exact predecessor digest |
| `candidate_checkpoint_sequence` | Must be the next permitted sequence |
| `candidate_checkpoint_digest` | Exact candidate checkpoint digest |
| `candidate_journal_head_sequence` | Exact contiguous journal head |
| `candidate_journal_head_digest` | Exact journal head digest |
| `signing_key_id`, `signing_key_purpose` | Public identity references only |
| `canonical_request_digest` | Digest of the canonical immutable request, excluding this digest field as defined by the selected format |

Same `advancement_id` + same canonical request digest is an idempotent retry. Same `advancement_id` + a different digest is a permanent conflict and MUST be rejected and audited. The ID MUST NOT be reused across authorities or generations.

### 2.5 Receipt envelope

Every durable receipt MUST bind:

- receipt protocol version and receipt kind (`PREPARED`, `REGISTRY_COMMITTED` or `COMMITTED`);
- immutable `receipt_id` and issuer identity;
- authority identity tuple;
- `advancement_id` and canonical request digest;
- exact predecessor and candidate checkpoint sequence/digest;
- issuer-local monotonic sequence or commit reference;
- receipt-specific evidence digest;
- signature/authentication metadata appropriate to the issuer.

A timestamp is audit metadata only. It MUST NOT substitute for monotonic sequence, authenticated lookup, durable acknowledgement or independent freshness verification.

A Witness COMMITTED receipt MUST additionally bind the exact Registry receipt digest and the Witness's matching PREPARED receipt identity/digest. A Registry receipt MUST bind the exact advancement_id, request digest, predecessor, candidate, generation and durable Registry commit reference.

## 3. Protocol roles and allowed operations

| Principal | Allowed | Explicitly forbidden |
|---|---|---|
| Journal writer | Append new valid events; read back own append result | Rewrite/delete history; change Root/ERA, Registry, Witness or Gate state |
| Snapshot signer | Read committed journal state; sign permitted checkpoints | Mutate journal; sign Product commands or Root manifests; administer Registry/Witness/Gate |
| Witness 1 / Witness 2 | Validate immutable request; append own PREPARED/COMMITTED evidence; authenticated lookup | Write the other Witness; administer Registry/Gate; rewrite prior receipts |
| Registry | Authenticated linearizable CAS; durable lookup/current-head read | Accept rollback, fork or non-monotonic candidate; administer Witness history |
| Reconciliation coordinator | Submit/retry exact request; read and verify evidence; advance protocol only through scoped APIs | Sign/forge receipts; alter request; administer Registry/Witness/Root/Journal/Gate; clear unresolved state |
| Recovery Gate | Enforce current external trust/freshness and closed/open readiness state under its approved control plane | Trust Product DB or restored backup as freshness authority; accept 1-of-2 Witness evidence |
| Product Runtime / Django / Product signer | Use the existing narrowly scoped Product command path | Administer or write journal, Registry, Witness, Root, ERA or Recovery Gate state |

The Registry/Recovery Gate, Witness 1 and Witness 2 MUST remain separate failure and administration domains per DM-115. A logical role name does not establish independence.

## 4. Advancement state machine

### 4.1 Durable evidence states

The protocol has only these durable advancement evidence milestones:

1. **PREPARED:** both Witnesses have independently validated and durably recorded the same immutable request.
2. **REGISTRY_COMMITTED:** Registry has performed the linearizable compare-and-set and durably recorded the exact advancement.
3. **COMMITTED:** both Witnesses have independently verified the exact Registry receipt against their PREPARED records and durably recorded COMMITTED.

The operation is **COMPLETE** only when all five relevant durable facts are independently verifiable: Witness 1 PREPARED, Witness 2 PREPARED, Registry COMMITTED, Witness 1 COMMITTED and Witness 2 COMMITTED.

COMPLETE is a derived verified outcome, not an additional receipt that a coordinator may fabricate.

### 4.2 Allowed transition order

`NEW → W1_PREPARED + W2_PREPARED → REGISTRY_COMMITTED → W1_COMMITTED + W2_COMMITTED → COMPLETE`

- Registry CAS MUST NOT be attempted until both PREPARED receipts are durable and verified.
- Neither Witness may record COMMITTED until it has independently verified the exact Registry commit receipt.
- The caller MUST NOT receive final success until both COMMITTED receipts are durable and verified.
- No later advancement for the same authority generation may overtake an unresolved advancement.
- No degraded 1-of-2 mode, timeout success, operator assertion or manual pending-marker deletion is permitted.

### 4.3 Non-success and quarantine states

The coordinator may maintain derived operational labels such as `PENDING_PREPARED`, `PENDING_REGISTRY`, `PENDING_WITNESS_COMMIT`, `CONFLICT` and `QUARANTINED`. These labels do not replace the authoritative records.

There is no timeout-driven ABORTED state. A request may be treated as not committed only when the Registry independently proves no matching commit exists, its current head is exactly the expected predecessor, and neither Witness has conflicting COMMITTED evidence. Any ambiguous Registry result remains pending and fail-closed.

## 5. Logical API contracts

These are logical operations. Transport, endpoint naming and authentication technology remain implementation selections subject to review.

| Operation | Caller → authority | Required input | Required result |
|---|---|---|---|
| `prepare_advancement` | Coordinator → each Witness | Exact immutable request | Durable PREPARED receipt or exact existing receipt for same ID/digest |
| `get_advancement` | Coordinator → each Witness | authority_id, generation, advancement_id | Authenticated state, request digest and durable receipt references |
| `commit_advancement` | Coordinator → Registry | Exact request plus both PREPARED receipt proofs | Durable Registry receipt after linearizable CAS and read-after-write verification |
| `get_advancement` | Coordinator → Registry | authority_id, generation, advancement_id | Exact commit status/receipt or authenticated proof of absence |
| `get_current_head` | Verifier/coordinator → Registry | authority_id, generation | Independently authenticated current monotonic head |
| `finalize_advancement` | Coordinator → each Witness | Exact request, matching PREPARED proof and exact Registry receipt | Durable COMMITTED receipt or exact existing receipt |
| `verify_advancement` | Verifier → independent sources | authority/generation/advancement_id | COMPLETE only after all required evidence and freshness checks pass |

Every operation MUST be authenticated and authorized for its specific principal and purpose. Reads used for reconciliation MUST be authenticated; unauthenticated 404/empty responses are not proof of absence.

### 5.1 Idempotency behavior

- Exact repeat of `prepare_advancement`: return the same durable PREPARED evidence; do not append a semantically new receipt.
- Exact repeat of Registry CAS: return the same durable Registry result if the same advancement_id and request digest already committed.
- Exact repeat of `finalize_advancement`: return the same durable COMMITTED evidence.
- Same ID with different request digest: permanent conflict; no overwrite.
- A response timeout after a write is an unknown outcome, not a failed write.
- A retry MUST query by the original advancement_id before attempting any operation that could create new durable state.

## 6. Transaction and durability boundaries

No distributed transaction is assumed. Each domain commits its own durable record.

1. **Journal transaction:** validate event identity, predecessor and contiguous sequence; append immutable event; commit; perform authenticated read-after-write verification.
2. **Checkpoint step:** construct checkpoint for the exact verified journal head; sign using the authorized snapshot key; verify signature and manifest/key purpose.
3. **Witness PREPARED transactions:** each Witness independently validates the request and appends its own durable PREPARED evidence; each performs authenticated read-after-write verification.
4. **Registry transaction:** linearizable CAS requires the exact expected predecessor and valid monotonic candidate; atomically persist advancement identity, request digest and candidate head; commit; perform authenticated read-after-write verification.
5. **Witness COMMITTED transactions:** each Witness verifies the exact Registry receipt and its own PREPARED record, appends COMMITTED evidence, commits and performs authenticated read-after-write verification.
6. **Completion verification:** independently read all required evidence and current trust/head state. Only then derive COMPLETE and permit a success acknowledgement.
7. **Local projection:** for revocation, apply the one-way local REVOKED projection only after DM-108/DM-110 ordering and all Registry/Witness completion evidence hold.

A local database transaction cannot atomically commit external journal, Registry and Witness state. Recovery is therefore evidence-driven and idempotent, never compensation by deleting or rewriting a prior external record.

## 7. Retry and reconciliation decision table

| Observed evidence | Required action | Final success |
|---|---|---|
| No PREPARED evidence | Retry same request and advancement_id | No |
| One PREPARED receipt only | Retry/query missing Witness; do not call Registry | No |
| Both PREPARED; no Registry commit proven | Submit exact CAS or reconcile authoritative Registry state | No |
| Registry response lost; commit may exist | Query Registry by same advancement_id and digest | No, until both Witnesses COMMITTED |
| Registry commit proven; one/both Witness COMMITTED missing | Retry exact finalization to each missing Witness | No |
| All receipts exist but response lost | Re-read and verify all exact receipts and current head | Yes, only after verification |
| Registry unavailable / outcome unknown | Preserve unresolved state; keep gate closed; retry later | No |
| Witness unavailable after Registry commit | Preserve unresolved state; block later advancement; recover exact Witness history | No |
| Same ID with changed digest | Reject, audit and quarantine as conflict | No |
| Receipt mismatch, fork, generation mismatch or stale head | Quarantine, preserve evidence and invoke incident procedure | No |
| Registry proves no commit, predecessor unchanged, no conflicting COMMITTED receipt | Exact request may be retried; no new ID | No, until full protocol completes |

The coordinator MUST NOT infer Registry absence from a timeout, network error, stale cache or unauthenticated lookup. It MUST NOT create a new advancement_id to escape an unresolved operation.

## 8. Revocation workflow integration

The following sequence is mandatory and preserves DM-108/DM-110:

1. Authorize the revocation request and identify the exact target key and authority generation.
2. Quiesce signed-command ingress and drain or conclusively fence in-flight signed-command transactions.
3. Append the immutable revocation event to the independent journal and verify durable acknowledgement.
4. Create and verify the checkpoint for the exact journal head.
5. Create one immutable advancement request and stable advancement_id.
6. Obtain and verify PREPARED from both independent Witnesses.
7. Commit the exact candidate through Registry linearizable CAS; verify the durable Registry receipt.
8. Obtain and verify COMMITTED from both Witnesses, each bound to the same Registry receipt.
9. Independently verify the latest trust state, Registry head, journal continuity and all five evidence records.
10. Only then declare revocation effective, apply the local one-way REVOKED projection and follow the separately controlled ingress-resumption policy.

Any failure after quiescence keeps affected ingress closed. Recovery resumes the exact operation; it does not undo the journal event, fabricate a receipt or accept a partial quorum.

## 9. Error taxonomy

Implementations MUST map transport/database/provider-specific failures into stable semantic classes. Exact numeric codes and wire representation are deferred.

| Class | Meaning | Retry policy | Gate behavior |
|---|---|---|---|
| `INVALID_REQUEST` | Missing, malformed or unsupported request | No retry without corrected new operation | Closed |
| `AUTHENTICATION_FAILED` | Caller/issuer identity cannot be established | No blind retry; security audit | Closed |
| `AUTHORIZATION_DENIED` | Authenticated principal lacks operation permission | No retry until policy correction | Closed |
| `IDEMPOTENCY_CONFLICT` | Same ID, different canonical request | Permanent rejection; incident/audit | Closed |
| `PREDECESSOR_MISMATCH` | Registry head differs from expected predecessor | Reconcile; never rewrite candidate silently | Closed |
| `UNAVAILABLE` | Authority cannot be reached | Retry exact operation after recovery | Closed |
| `OUTCOME_UNKNOWN` | Write may have committed but acknowledgement is missing | Authenticated lookup by same ID | Closed |
| `DURABILITY_UNPROVEN` | Write response exists but durable read-after-write proof missing | Retry/verify exact operation | Closed |
| `STALE_OR_ROLLBACK` | Epoch, sequence, manifest or head regressed | Quarantine/security incident | Closed |
| `EVIDENCE_CONFLICT` | Receipts or independent sources disagree | Quarantine/security incident | Closed |
| `COMPLETE` | All required evidence and freshness checks verified | Return original result | Gate may proceed subject to all other gates |

A retryable transport error MUST NOT be translated into success, a terminal negative result or an automatic abort.

## 10. Observability and audit contract

Emit structured, redacted events for:

- advancement requested, prepared by each Witness, Registry CAS attempted/committed/rejected, finalized by each Witness, completed, unresolved, quarantined;
- idempotent retry count and age of unresolved operations;
- Registry CAS conflicts and unknown outcomes;
- missing/unavailable Witness, receipt mismatch and stale/forked head;
- journal append/checkpoint publication lag and revocation quiescence duration;
- gate-closed reason and any attempted unauthorized operation.

Every operational record should correlate authority_id, generation, journal_generation, advancement_id, request digest, checkpoint/head sequence and digest, receipt IDs, issuer identity, commit reference, protocol version, environment and trace/correlation ID.

Never log private keys, seeds, secret shares, credentials, session tokens or raw sensitive command payloads. Numeric alert thresholds, retention periods, SLO/RTO/RPO and operator ownership MUST be derived from measured workload and qualified infrastructure; this design invents none.

## 11. Minimum implementation test matrix

| Test ID | Scenario | Required assertion |
|---|---|---|
| B9-B-01 | Missing/unknown protocol version or required field | Reject before durable mutation |
| B9-B-02 | Same advancement_id and same digest retried | One logical operation; same receipt identities |
| B9-B-03 | Same advancement_id with changed digest | Permanent conflict; no overwrite |
| B9-B-04 | Only one Witness PREPARED | Registry CAS is not attempted |
| B9-B-05 | PREPARED write commits but response is lost | Lookup finds exact receipt; retry is idempotent |
| B9-B-06 | Registry CAS commits but response is lost | Same-ID lookup finds exact commit; no second advancement |
| B9-B-07 | Registry response unavailable and outcome unknown | No abort, no new ID, gate remains closed |
| B9-B-08 | Registry CAS with stale predecessor | No candidate overwrite; reconcile conflict |
| B9-B-09 | One Witness unavailable after Registry commit | No success; unresolved operation blocks later advancement |
| B9-B-10 | One Witness COMMITTED response lost | Lookup verifies exact durable receipt; same result returned |
| B9-B-11 | Registry receipt does not match PREPARED request | Witness rejects COMMITTED |
| B9-B-12 | One Witness history rolled back/lost | No 1-of-2 success; exact history recovery or generation disabled |
| B9-B-13 | Concurrent identical requests | One logical advancement and exact shared result |
| B9-B-14 | Concurrent different candidates from same predecessor | At most one linearizable CAS succeeds |
| B9-B-15 | Later advancement while prior one unresolved | Later advancement rejected/blocked |
| B9-B-16 | Registry/Witness returns unauthenticated absence | Not treated as proof of non-commit |
| B9-B-17 | Journal event tamper, gap, fork or truncation | Latest-head verification fails closed |
| B9-B-18 | Signed but stale checkpoint or retired key | Rejected for current readiness |
| B9-B-19 | Revocation local projection attempted before both COMMITTED receipts | Projection/complete acknowledgement blocked |
| B9-B-20 | Runtime/Product signer attempts authority administration | Denied and audited |
| B9-B-21 | Common identity/admin/control-plane compromise | Independence qualification fails; gate closed |
| B9-B-22 | Audit/log inspection | No secret or sensitive payload leakage |

Tests MUST run with disposable synthetic identities and throw-away keys in isolated environments. Passing these tests is not provider qualification, Staging acceptance, restore rehearsal or rollout authorization.

## 12. Open implementation selections — intentionally not decided here

The following remain explicit gates and MUST NOT be silently inferred from this design:

1. Canonical serialization format/library and version negotiation details.
2. Approved hash/signature algorithms, crypto library versions and key-provider mechanism.
3. Registry technology and documented proof of linearizable CAS and durable acknowledgement.
4. Witness storage/append-only mechanism, independent key custody, authenticated lookup and read-after-write semantics.
5. Concrete API transport, authentication protocol, network boundaries and service deployment model.
6. Journal/checkpoint storage technology and exact durability/replication semantics.
7. Time source policy for audit metadata and clock-health requirements.
8. Provider/failure-domain topology, named administrators, custodians, trustees and observers.
9. Numeric SLO/RTO/RPO, alert thresholds, retention/capacity limits and on-call ownership.
10. Exact local projection transaction and separately controlled ingress-resumption procedure.

Each selection requires a traceable security/operational review and evidence that it preserves DM-108…DM-115. Any proposed weakening requires a new explicit owner decision.

## 12.1 Root/ERA trust-transition interface supplement (PB-03)

The provider-neutral logical decomposition for bootstrap ceremony evidence, independent Root/ERA fingerprint confirmation, 2-of-3 quorum and observer records, Root-signed manifests, routine Root/key rotation, ERA-authorized emergency re-anchoring, atomic trust-store compare-and-swap, unknown-outcome reconciliation and permanent ERA-loss behavior is specified in `F1_STAGE8_B9_PHASE_B_ROOT_ERA_TRUST_TRANSITION_INTERFACES_v1.md`. This is a proposed supplement only: PB-03 remains open pending independent reconciliation against DM-109/DM-114. It does not select algorithms, threshold technology, providers, people or infrastructure and does not authorize implementation.

## 12.2 Registry continuity and recovery interface supplement (PB-04)

The provider-neutral logical decomposition for two-Witness continuity records/heads, authenticated lookup and absence evidence, backup reconciliation, Registry quarantine/rebuild, exact-history verification, Witness outage/loss and authority-generation disablement is specified in `F1_STAGE8_B9_PHASE_B_REGISTRY_CONTINUITY_AND_RECOVERY_INTERFACES_v1.md`. This is a proposed supplement only: PB-04 remains open pending independent reconciliation against DM-110/111/112/113/115. It does not select providers or authorize restore/implementation.

## 12.3 Local revocation projection and restore-evidence supplement (PB-05)

The provider-neutral logical decomposition for the one-way local REVOKED projection, event-to-audit mapping, signer key-disablement evidence, partial-failure reconciliation, exact-target restore bundle and zero-write proof for pre-signed/unconsumed command rejection is specified in `F1_STAGE8_B9_PHASE_B_LOCAL_REVOCATION_AND_RESTORE_EVIDENCE_INTERFACES_v1.md`. This is a proposed supplement only: PB-05 remains open pending independent reconciliation against DM-108/109/110/113 and B5. It does not authorize implementation, grants, restore or operational actions.

## 12.4 Product command and signer-custody interface supplement (PB-06)

The provider-neutral logical decomposition for caller-owned UUIDv4 command identity, actor/operation scoping, canonical semantic digest, replay/authorization/concurrency behavior, dedicated signer request/response, Product key-purpose separation and revocation disablement is specified in `F1_STAGE8_B9_PHASE_B_PRODUCT_COMMAND_AND_SIGNER_INTERFACES_v1.md`. This is a proposed supplement only: PB-06 remains open pending independent reconciliation against B5/B8 and DM-108/109/116. It does not authorize implementation, key operations or deployment.

## 12.5 Protocol completion versus Recovery Gate readiness (PB-07)

The explicit separation among ADVANCEMENT_COMPLETE, local projection completion, restore-evidence verification, one-time readiness authorization, activation reservation, lease issuance, DB lease activation, external ingress enablement and separate Phase J ROLLOUT_APPROVED is specified in `F1_STAGE8_B9_PHASE_B_PROTOCOL_COMPLETION_VS_GATE_READINESS_v1.md`. The receipt-driven activation sequence is not a distributed atomic transaction; partial/unknown outcomes remain closed. PB-07 remains OPEN pending restore-safe target identity and Gate lease trust resolution.

## 12.6 PB-01 adversarial admission-fence review

The architecture-lead adversarial review `F1_STAGE8_B9_PHASE_B_PB01_ADMISSION_FENCE_ADVERSARIAL_REVIEW_v1.md` evaluates the proposed Gate-only DB identity, GateAdmissionLease and L0 barrier against Stage 5, P3, PB-03 and PB-07. It records six blocking items: restore-safe live-target identity and anti-rollback; receipt-driven cross-domain activation; independent Gate lease trust; lease scope/replay semantics; separate least-privilege DB execution/control capabilities; and L0 close/failover/lock-order proof. The candidate is not approved and PB-01 remains OPEN.

## 13. Phase B exit criteria

Phase B may be marked design-complete only when:

- every logical record and receipt has a versioned field contract and unambiguous identity;
- every cross-domain operation has authenticated request/response and durable lookup semantics;
- all state transitions, crash points, unknown outcomes and retry paths are specified;
- transaction boundaries and durability acknowledgements are explicit;
- Gate readiness activation across external Gate and Product PostgreSQL has a receipt-driven, fail-closed protocol with no assumed distributed atomicity;
- live target identity and Gate trust/generation are proven independently of restorable Product DB state;
- Gate execution/control identities and L0 lock/failover semantics are fully specified and reconciled with Stage 5/P3;
- revocation ordering remains consistent with DM-108/DM-110;
- the 2-of-2 rule, independent failure domains and Root/ERA separation remain intact;
- each invariant maps to one or more reproducible tests;
- all implementation/provider/operational selections remain visibly gated rather than guessed;
- an independent design review finds no conflict with the approved contracts.

**Cross-contract review:** `F1_STAGE8_B9_PHASE_B_CROSS_CONTRACT_RECONCILIATION_v1.md` records internal reconciliation across PB-01…PB-07. The PB-01 adversarial review records six concrete blocking gaps. Neither document is independent security sign-off.

**Current status:** This document supplies the first consolidated implementation-level decomposition. The 2026-12-05 design review recorded blocking completeness findings PB-01…PB-07 in `F1_STAGE8_B9_PHASE_B_DESIGN_REVIEW_FINDINGS_v1.md`. Phase B is NOT CLOSED until those interface/state/evidence contracts are completed and independently reconciled against DM-108…DM-115. This does not authorize Phase C/D or change B9 status. B9 remains OPEN and the Feature Flag remains OFF.
