# F1 Stage 8 — B9 Independent Revocation Authority Contract

**Status: OWNER-APPROVED ARCHITECTURE BASELINE (DM-108); implementation and operational proof remain OPEN.**  
**Scope:** provider-neutral Phase 1 contract for preserving key revocation across product-database restore.  
**Authority:** owner approval recorded 2026-11-30. This document does not authorize provider choice, code, schema, SQL, migration, key operation, role/grant change, deployment, restore, D4 or Feature Flag enablement.

## 1. Decision and non-goals

Option A is approved as the Phase 1 architecture: an independent append-only revocation journal, authority-signed canonical snapshots, and an external recovery gate. The independent authority is the recovery source of truth for revocation state; the product database remains the local enforcement projection.

The design is provider-neutral. It does not select a cloud, Secret Manager, database, object store, endpoint, transport, serialization library, signature algorithm, or infrastructure topology. Those are implementation decisions requiring evidence and, where material, separate owner approval.

Phase 1 does not require an online authority lookup for every signed Product-create command. It does require the independent authority to be available for a revocation operation and for recovery readiness. If unavailable, the system fails closed.

## 2. Trust domains and responsibilities

1. **Revocation Authority (RA):** accepts authorized revocation events, assigns a strictly increasing global sequence, maintains an append-only hash-linked journal, and produces signed snapshots. It is outside the product database's backup/restore and administrative rollback domain.
2. **Authority signing trust:** the snapshot-signing key and trust anchor are separate from Product command-signing keys. Private authority key material is never stored in the product database, application logs, or Git.
3. **Revocation operator:** initiates a revocation under an approved operator ceremony. The authority authenticates the actor and records approver/observer evidence.
4. **Reconciliation coordinator:** obtains and verifies authoritative state, applies missing revocations through the existing key-administration boundary, and submits evidence to the external recovery gate. It is not the Runtime DB role.
5. **External recovery gate:** controls whether signed-command ingress may be enabled for a specific deployment/restore target. Its state and authorization must not be recoverable solely from the product database.
6. **Product database:** stores the key registry and append-only key_audit_log projection. It enforces REVOKED status during command verification but is not authoritative for post-marker revocation history.
7. **Product signer and Runtime:** neither may write, rewrite, delete, reorder, or sign authority revocation events. Runtime receives no RA, authority-key, recovery-gate administration, or key-admin privilege.

## 3. Canonical revocation event contract

Each event is immutable and contains, at minimum:

| Field | Requirement |
|---|---|
| format_version | Explicit version for canonical encoding and validation rules. |
| event_id | Globally unique immutable identifier generated before submission; retries reuse it. |
| event_type | Phase 1 supports irreversible KEY_REVOKED. Unknown event types fail closed. |
| key_id | Immutable identifier of the Product public key; never a mutable display name. |
| sequence | Authority-assigned, strictly increasing global sequence. Callers cannot choose it. |
| previous_head | Digest/reference of the immediately preceding committed journal head. |
| occurred_at | Authority-recorded UTC timestamp; ordering is governed by sequence, not wall-clock time. |
| actor | Authenticated initiating principal identifier. |
| approval_evidence | References/identifiers for required independent approver and observer evidence. |
| reason_code | Controlled non-secret reason classification; sensitive free-form details are excluded. |
| payload_digest | Digest of the canonical event payload. |
| authority_receipt | Durable receipt binding event ID, sequence, payload digest and resulting head. |

Canonicalization must be deterministic and versioned. The journal rejects a repeated event ID with different canonical content, a sequence/head discontinuity, an unknown format, or conflicting key identity. Exact retries of the same event are idempotent and return the original durable receipt. A committed revocation is irreversible; no event may reactivate a revoked key.

No private seed, secret value, command signature, raw signed envelope, customer payload, or database credential is included in an event.

## 4. Journal and head invariants

- The journal is append-only: no update, delete, truncate, rewrite, or sequence reuse.
- The authority serializes commits so every accepted event has one unique sequence and one predecessor head.
- A committed event is durable under the approved authority durability policy before a success receipt is returned.
- The head is a cryptographic commitment to the ordered event history. Consumers verify the full chain or a verifiable checkpoint/proof rooted in the configured trust anchor; a caller-supplied sequence alone is insufficient.
- Event ID uniqueness and key revocation monotonicity are enforced by the authority, not merely by application code.
- The authority retains enough journal and snapshot history to reconstruct the current revoked-key set. Phase 1 introduces no automatic deletion policy for revocation evidence.
- Replication may improve durability but does not replace linearizable commit/head semantics or restore-time freshness checks. Required failure-domain and synchronous durability guarantees must be defined before provider selection.

## 5. Revocation transaction protocol (event-first, fenced)

A revocation becomes effective only through this ordered protocol:

1. Authenticate the initiating operator and validate the immutable key ID and approval requirements.
2. Close the external signed-command ingress gate for every path capable of invoking the signed-command database function. A Django-only check is insufficient.
3. Drain or conclusively fence all in-flight signed-command transactions. A transaction that cannot be proven complete or fenced prevents progression. The gate establishes a generation/fencing token so stale workers cannot resume under an earlier open state.
4. Append and durably commit the KEY_REVOKED event in the independent authority. Obtain and persist the authority receipt/head.
5. Apply the existing one-way local key transition to REVOKED through the approved key-admin boundary, recording the matching external event ID, sequence and receipt digest in local audit evidence.
6. Verify local key state is REVOKED, local audit evidence matches the authority event, and no signing path can use the revoked private seed.
7. Reconcile partial failure idempotently. Only after the external event and local projection are verified may the gate reopen under a fresh generation.

**Failure rule:** if the external event commits but the local transition or verification fails, the event remains authoritative, the operation is pending, and signed-command ingress stays closed. Retry reconciliation using the same event ID. Never roll back or delete the authority event to make local state appear consistent.

The protocol must prevent a command from being accepted between authority commit and local REVOKED transition. Quiescence and fencing are preconditions, not optional operational niceties.

## 6. Snapshot contract

A snapshot is a signed, canonical representation of authority state at one committed head. It contains:
- snapshot format/version;
- authority identity and trust-key identifier;
- monotonically increasing head sequence and head digest;
- previous snapshot/head reference;
- snapshot creation time;
- complete current set of revoked immutable key IDs (or a formally verifiable equivalent that reconstructs the complete set);
- digest/commitment to the journal range represented;
- signature over the canonical snapshot bytes.

The authority snapshot-signing key is distinct from Product command-signing keys. Verification requires a separately provisioned trust anchor and strict algorithm/key-ID allow-list. The trust-bootstrap, trust-manifest, anti-rollback, key-rotation and compromise-recovery architecture is owner-approved under DM-109 and refined by DM-114. Its binding contract is `docs/design/F1_STAGE8_B9_TRUST_BOOTSTRAP_AND_AUTHORITY_KEY_CUSTODY_CONTRACT.md`; the proposal file is retained as historical design material only. Provider, concrete cryptographic implementation, ceremonies and operational proof remain open. An unsigned, malformed, altered, unknown-version, untrusted-key, invalid-signature, stale, or lower-sequence snapshot is rejected.

A valid signature alone does not establish freshness. The coordinator must establish that the snapshot represents the latest authoritative head using an independently authenticated head-discovery path. A cached snapshot or a snapshot restored from the product database cannot establish freshness.

Snapshot generation and distribution are idempotent. Repeated delivery of the same snapshot is a no-op after verification; conflicting content for the same snapshot identity fails closed.

## 7. Restore reconciliation protocol

The recovery coordinator executes this sequence against a newly restored, isolated target:

1. Keep signed-command ingress closed and Feature Flag OFF. Assign a unique restore-generation identity and record target, restore marker and exact candidate release.
2. Establish the target database and Installer state (pre-install and installed-state cases remain distinct), without enabling signed traffic.
3. Discover the latest RA head through the independent authenticated authority channel. Do not derive freshness from restored DB rows.
4. Retrieve a snapshot at that head; validate trust, signature, canonical encoding, chain/head consistency and completeness of the revoked-key set.
5. Compare the restored key registry with the authoritative revoked set. Apply every missing revocation through the key-admin boundary. Revocation always dominates any restored ACTIVE/retired state.
6. Verify every affected key is locally REVOKED, corresponding audit projection matches the event receipt, and signer access to the private seed is disabled.
7. Exercise a pre-signed but unconsumed command for each synthetic revoked test key. It must be rejected before Product, history, command-ledger, nonce-ledger or outcome writes occur.
8. Verify Installer v5, strict privilege census, append-only controls, replay/nonce invariants and required role/ownership reconciliation independently.
9. Submit the complete evidence bundle to the external recovery gate. It may authorize readiness only for the exact target identity, restore generation/marker, candidate release, verified authority head and evidence digest.
10. Open signed-command ingress only after the external gate issues a fresh, non-reusable readiness authorization and all independent deployment checks pass.

Pre-install recovery must report the expected uninstalled state; installed-state recovery must pass Installer v5 verification. Neither state may bypass revocation reconciliation.

## 8. External recovery-gate state machine

Minimum logical states:

- **CLOSED:** default state; signed-command ingress denied.
- **QUIESCING:** new requests denied while in-flight work is drained/fenced.
- **RECONCILING:** restore/revocation projection and evidence checks are in progress.
- **READY:** exact target has a valid readiness authorization for the verified authority head and candidate release.
- **BLOCKED:** an invariant, authority, evidence, signature, freshness, or reconciliation check failed; reviewed recovery is required.

Transitions are controlled by the external gate, not a database boolean. Every transition is authenticated and audited. READY authorization is bound to a one-time deployment/restore generation and cannot be replayed for another target, marker, release or authority head. Any new revocation, restore, target change, release change, authority-head change requiring reconciliation, gate uncertainty, or loss of trust returns the path to CLOSED/BLOCKED until revalidated.

A local DB readiness column may be used as diagnostic projection only; it is never sufficient authorization to open traffic.

## 9. Failure and concurrency semantics

| Condition | Required result |
|---|---|
| Authority unavailable before event commit | Do not report revocation complete; keep gate closed while operation is unresolved. |
| Authority event committed; DB transition fails | Keep gate closed; reconcile same event idempotently. |
| DB transition attempted before authority commit | Protocol violation; prevent completion and keep gate closed. |
| In-flight transaction cannot be drained/fenced | Do not commit effective revocation event; keep ingress closed and escalate. |
| Authority head unavailable during restore | Recovery blocked; no signed traffic. |
| Snapshot invalid, stale or lower than independently discovered head | Reject; no fallback to restored DB. |
| Revoked key absent from restored registry | Stop for reviewed reconciliation; never silently skip. |
| Restored key ACTIVE but authority says revoked | Apply REVOKED and prove pre-signed command rejection. |
| Duplicate event ID with identical content | Idempotent return of original receipt. |
| Duplicate event ID with different content or broken chain | Reject and raise security signal. |
| Authority signing key suspected compromised | Suspend snapshot trust; re-anchor under separate controlled ceremony; remain blocked. |
| Recovery-gate service unavailable or state uncertain | Deny signed-command ingress. |

## 10. Minimum acceptance evidence

B9 cannot close until an isolated rehearsal proves all of the following:

1. A throw-away key is active and can sign a valid synthetic command.
2. A backup/PITR marker is captured before revocation.
3. Revocation executes with ingress quiescence and transaction drain/fencing; authority receipt is durable before local REVOKED projection.
4. Restore the older marker into a new target and independently discover a later authority head.
5. Reconcile the key to REVOKED and reject a pre-signed, unconsumed command.
6. Confirm zero writes to Product, history, command ledger, nonce ledger and outcome for the rejected command.
7. Prove exact duplicate event retry is idempotent; conflicting event ID reuse is rejected.
8. Prove stale/lower-sequence/altered/unsigned/invalid-signature snapshots and unavailable authority fail closed.
9. Simulate authority commit followed by DB outage; prove gate remains closed until successful reconciliation.
10. Simulate concurrency at the quiescence boundary; prove no command can commit after the fence and before revocation becomes effective.
11. Prove readiness authorization is target/restore-generation/marker/release/head-bound and non-replayable.
12. Prove journal and snapshot evidence survive product DB rollback/loss and ordinary DB backup restore.
13. Verify authority backup/recovery, operator separation, audit completeness, access logging, secret redaction and measured restore duration.
14. Repeat for pre-install and installed-state recovery expectations without conflating their Installer outcomes.

Evidence records exact candidate commit, authority head, restore marker/generation, target identity, Installer manifest hash, DB/extension version tuple, operators/approvers, timestamps, test outcomes and redacted artifact references. Never store private seeds, credentials, raw customer payloads or sensitive dumps in GitHub/CI.

## 11. Decisions deliberately deferred

The following are not selected by this architecture approval and must be resolved before implementation/provider commitment:
- authority provider and hosting/failure domains;
- authority API/transport and authentication mechanism;
- canonical encoding and concrete digest/signature algorithms;
- trust-anchor bootstrap, rotation, backup and recovery ceremony (binding trust hierarchy approved by DM-109; see `docs/design/F1_STAGE8_B9_TRUST_BOOTSTRAP_AND_AUTHORITY_KEY_CUSTODY_CONTRACT.md`; implementation selections remain deferred);
- exact operator/approver/observer identities and authorization policy;
- recovery coordinator implementation and external gate enforcement point;
- journal replication and durability acknowledgement policy;
- authority snapshot cadence/size and operational retention controls;
- alert routing, SLOs and measured recovery-time objectives.

These choices must satisfy this contract and undergo security review. Any change weakening append-only history, monotonic revocation, event-first ordering, fencing, independent freshness, or fail-closed recovery requires explicit owner re-approval.

## 12. Related binding contract — DM-110 journal integrity and freshness

The owner approved the additional tamper-evident event-chain, signed-checkpoint and independently anchored monotonic-head requirements under DM-110. The binding details and mandatory acceptance tests are in `docs/design/F1_STAGE8_B9_JOURNAL_INTEGRITY_AND_FRESHNESS_CONTRACT.md`. Revocation completion now requires durable journal acknowledgement plus independent checkpoint-registry receipt before local REVOKED projection; ingress remains quiesced if either step fails. Registry topology and concrete mechanisms remain deferred.

## 13. Current status

**Architecture: APPROVED. Implementation: NOT STARTED / NOT AUTHORIZED. Operational rehearsal: OPEN. B9: OPEN.**

No provider, code, schema, SQL, migration, role/grant, key, deployment, restore, D4 or Feature Flag action is authorized by this document. Keep CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0.
