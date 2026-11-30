# F1 Stage 8 — B9 Journal Integrity and Freshness Assurance Proposal

**Decision:** DM-110  
**Status:** PROPOSAL ONLY — pending explicit owner approval (2026-11-30).  
**Parent decisions:** DM-108 (independent revocation authority), DM-109 (trust bootstrap and authority-key custody).  
**Scope:** tamper evidence, completeness, ordering and freshness of the independent revocation journal and its snapshots/checkpoints.

## 1. Problem statement

An append-only journal and signed snapshot are not sufficient by themselves to prove that the verifier has the newest complete history. A privileged failure, malicious operator or restore could truncate the journal tail, substitute an older internally valid copy, fork history, replay a prior checkpoint or present a validly signed but stale snapshot.

A hash chain detects changes to retained records, but does not by itself detect deletion of a suffix. A valid signature proves who signed the presented object, not that it is the latest object. This proposal adds an independently retained monotonic commitment to the journal head.

## 2. Proposed integrity model

Use four logically distinct layers:

1. **Canonical journal events:** immutable, strictly sequenced events in the independent authority journal.
2. **Hash-linked event chain:** each event commits to its predecessor and its own canonical content.
3. **Signed head checkpoints:** the authority snapshot-signing component signs a canonical checkpoint identifying the exact journal head.
4. **Independent monotonic checkpoint registry:** the external recovery-gate trust state records the highest accepted checkpoint/head and rejects rollback, fork or stale presentation. It must be outside both the Product DB restore domain and the journal writer's administrative failure domain.

The checkpoint registry may be a separately protected component of the external recovery gate; it must not be a mutable table administered by the journal writer or Product Runtime. Whether an additional independent witness service is required remains an open decision.

## 3. Event-chain envelope

Each committed journal event should bind, at minimum:
- immutable authority ID and journal generation/epoch;
- monotonically increasing sequence number;
- globally unique event ID;
- event type and affected key ID;
- canonical event payload or privacy-preserving commitment to it;
- predecessor event digest (genesis marker for the first event);
- canonicalization/version identifier;
- event creation/commit metadata sufficient for audit.

The event digest is computed over a deterministic canonical envelope that includes the predecessor digest. Sequence gaps, duplicate sequence numbers, reused event IDs with different content, invalid predecessor links, duplicate/forked journal generations and malformed canonical encodings are rejected.

Concrete hash algorithm and canonical serialization are deliberately not selected here. A hash chain is tamper-evident, not independently authenticating; trust comes from access control, signed checkpoints and external head commitments.

## 4. Checkpoint and independent-head protocol

A checkpoint binds:
- authority ID and journal generation;
- highest contiguous sequence number;
- exact head event digest;
- previous checkpoint digest/sequence;
- trust epoch and manifest sequence under DM-109;
- checkpoint format/version and signing key ID/purpose.

Proposed ordering for a revocation:
1. Quiesce signed-command ingress and drain/fence in-flight signed-command transactions as required by DM-108.
2. Append the immutable revocation event to the independent journal and obtain durable journal acknowledgement.
3. Produce a signed checkpoint for the resulting exact head.
4. Commit the checkpoint/head commitment to the independent monotonic checkpoint registry. The registry rejects a lower sequence, changed digest at the same sequence, broken predecessor, wrong generation or stale trust epoch. It returns a durable receipt.
5. Only after both durable journal acknowledgement and independent checkpoint receipt may the revocation be declared effective and the local one-way REVOKED projection be applied.
6. If any step fails after ingress is quiesced, keep ingress closed and reconcile idempotently. Never roll back or delete the committed journal event.

This deliberately makes revocation completion dependent on the independent head commitment. If the registry is unavailable, the system must not claim successful revocation or reopen the affected signed-command path.

## 5. Snapshot and restore verification

A restore verifier must:
- load the DM-109 root trust anchor and verify the trust manifest;
- verify checkpoint signature, authority ID, journal generation, trust epoch, sequence and predecessor checkpoint linkage;
- independently query the monotonic checkpoint registry for the latest committed head (not accept a head supplied only by the journal or restored Product DB);
- fetch/verify the journal through that exact head and validate every sequence and predecessor link;
- reject missing suffixes, sequence gaps, forks, duplicate IDs, changed content, stale checkpoints and any journal/head mismatch;
- reconcile every post-marker revocation before readiness;
- bind the result to the exact restore target, marker/generation and candidate release.

A valid older checkpoint is useful historical evidence but cannot authorize current readiness. Timestamps alone do not establish ordering or freshness. If the latest head cannot be independently discovered, readiness fails closed.

## 6. Failure and attack handling

| Condition | Required response |
|---|---|
| Journal suffix missing or head below external registry | Reject; keep recovery gate closed; investigate data loss/tampering. |
| Same sequence with a different digest | Treat as fork/security incident; reject both new readiness and silent overwrite. |
| Sequence gap, predecessor mismatch or duplicate event ID with changed content | Reject and alert; no automatic repair by rewriting history. |
| Valid signature but checkpoint is not the registry's latest head | Reject as stale. |
| Registry unavailable or freshness uncertain | Fail closed; no restore readiness or signed-command ingress. |
| Journal unavailable after revocation ingress is quiesced | Keep ingress closed; reconcile from durable authority evidence. |
| Snapshot signer compromised | Follow DM-109 suspension/re-anchoring; do not trust its new checkpoints until root-authorized recovery. |
| Journal writer or storage administrator suspected compromised | Freeze readiness, preserve evidence, compare journal to independently retained checkpoint receipts and conduct controlled recovery. |
| Registry loss or suspected rollback | Do not bootstrap from the journal being checked; use a separately approved registry recovery ceremony and independent evidence. |

No component should silently truncate, rebuild or re-sequence a journal to make it appear consistent.

## 7. Retention, backup and operational evidence

- Preserve journal events and checkpoint receipts append-only under the already approved no-automatic-deletion policy (B6).
- Back up the journal and checkpoint registry independently; a backup is not authoritative until reconciled against the latest independently retained head.
- Record journal generation, highest sequence, head digest, checkpoint digest, trust epoch, manifest sequence, durable receipt ID, verification result and relevant restore marker.
- Monitor sequence lag, checkpoint publication lag, journal/registry disagreement, failed append/receipt, signature failures, fork/gap detection, restore verification failures and registry availability.
- Derive thresholds and SLOs from measured workload under B7; do not invent fixed alert thresholds in this proposal.
- Do not put private keys, credentials, raw command payloads or sensitive dumps in GitHub/CI logs.

## 8. Separation of duties

- Journal writer may append events but cannot alter or delete prior events, administer signing keys or change checkpoint-registry state.
- Snapshot signer may read committed journal state and sign checkpoints, but cannot rewrite the journal or administer the registry.
- Checkpoint registry accepts authenticated checkpoint commitments and enforces monotonicity; journal writer and Product Runtime cannot reset or lower its state.
- Root trust administration remains governed by DM-109.
- Product Runtime, Django workers and Product command signer have no journal, checkpoint-registry or recovery-gate administration privileges.

## 9. Mandatory isolated acceptance tests proposed

1. Alter, remove, reorder or insert a journal event; chain verification rejects it.
2. Delete a journal suffix while retaining an older valid checkpoint; the external registry detects the stale head.
3. Present a correctly signed but older checkpoint; restore readiness is denied.
4. Present same sequence with a different head digest; registry rejects the fork.
5. Present sequence gap, predecessor mismatch, duplicate event ID with changed content or journal-generation rollback; verification fails closed.
6. Attempt registry reset/rollback with journal-writer and Product Runtime identities; authorization is denied and audited.
7. Make registry unavailable during revocation; ingress remains quiesced and revocation is not reported complete.
8. Commit the journal event but fail checkpoint publication; retry is idempotent and ingress remains closed until the same event/head is independently anchored.
9. Restore Product DB and journal from older backups while registry remains current; all post-checkpoint revocations are recovered and pre-signed commands rejected.
10. Restore registry from an older backup; it must not self-authorize from the journal under examination. The separately approved registry recovery procedure is required.
11. Simulate concurrent appends and retries; exactly one contiguous sequence/head is committed without fork or lost event.
12. Verify signatures, trust epoch, manifest sequence, head freshness and restore-target binding together with DM-108/DM-109 tests.
13. Verify append-only retention, independent backups, audit records, role separation, access logs and redaction.

These tests are proposed additions to the DM-108/DM-109 acceptance suite. They do not close B9 until implementation and isolated rehearsal evidence are reviewed.

## 10. Open owner decisions and deferred choices

The owner approved the integrity model and its invariants on 2026-11-30. It does not select:
- concrete hash/signature algorithms or canonical serialization;
- whether the monotonic checkpoint registry is implemented inside the external recovery gate or as a separate witness service;
- registry replication, quorum, durability acknowledgement and disaster-recovery topology;
- checkpoint cadence for non-revocation operational snapshots (revocation checkpoints are proposed synchronously before declaring revocation effective);
- exact event schema, API/transport, storage technology or provider;
- operational SLOs, alert thresholds, retention measurement and named operators.

Any implementation must preserve contiguous ordering, tamper evidence, independently anchored freshness, no silent repair, fail-closed behavior and separation of duties. Weakening any of these requires explicit owner re-approval.

## 11. Current status

**DM-110 integrity/freshness architecture: APPROVED. Binding contract: `docs/design/F1_STAGE8_B9_JOURNAL_INTEGRITY_AND_FRESHNESS_CONTRACT.md`. Registry topology and mechanism selections remain deferred. B9 remains OPEN.**

DM-108 and DM-109 remain approved. This proposal authorizes no implementation, provider selection, code, schema, SQL, migration, key generation, secret creation, role/grant changes, deployment, restore, D4 or Feature Flag change. Keep `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.
