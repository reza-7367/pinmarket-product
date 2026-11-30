# F1 Stage 8 — B9 Journal Integrity and Freshness Assurance Contract

**Status: OWNER-APPROVED ARCHITECTURE BASELINE (DM-110, 2026-11-30).**  
**Parents:** DM-108 independent revocation authority; DM-109 trust bootstrap and authority-key custody.  
**Scope:** binding integrity, ordering, completeness and freshness invariants for the independent revocation journal.  
**Not authorized:** provider or technology selection, concrete cryptographic algorithms, key generation, secrets, infrastructure, code, schema, SQL, migrations, roles/grants, deployment, restore, D4 or Feature Flag changes.

## 1. Approved architecture

The revocation authority must combine four logically distinct controls:

1. **Canonical immutable journal events** with strict contiguous ordering.
2. **Predecessor-linked event integrity** so modification, reordering, insertion, deletion within retained history and forks are detectable.
3. **Authority-signed head checkpoints** identifying an exact journal generation, sequence and head digest.
4. **Independent monotonic checkpoint registry** outside both the Product DB restore domain and the journal writer's administrative failure domain. It preserves the latest accepted checkpoint/head and rejects rollback, stale presentation and conflicting forks.

The registry may be implemented as a separately protected component of the external recovery gate or as an independent witness service. DM-110 does not select between these topologies. Whichever topology is later selected must preserve the independence and authorization boundaries in this contract.

## 2. Journal event invariants

Every canonical event binds, at minimum:
- immutable authority ID and journal generation/epoch;
- monotonically increasing sequence number;
- globally unique event ID;
- event type and affected key ID;
- canonical event content or an approved privacy-preserving commitment;
- predecessor event digest (defined genesis marker for the first event);
- canonicalization/format version;
- sufficient commit metadata for audit and reconciliation.

Events are immutable once durably acknowledged. Sequence numbers are contiguous within a journal generation. The same event ID and identical semantic content may be retried idempotently; the same ID with different content is rejected. Sequence gaps, duplicate sequence numbers, malformed canonical encodings, predecessor mismatch, duplicate/forked generations and conflicting heads fail closed.

A hash chain alone does not prove that its suffix is complete or latest. It must always be checked against the independently maintained checkpoint registry.

## 3. Checkpoint invariants

A signed checkpoint binds:
- authority ID and journal generation;
- highest contiguous sequence number;
- exact head event digest;
- previous checkpoint digest and sequence;
- trust epoch and manifest sequence under DM-109;
- checkpoint format/version;
- snapshot-signing key ID and purpose.

Checkpoint signing follows DM-109. The authority snapshot-signing key is distinct from Product command keys and Root trust keys. The signer may sign only committed journal state; it cannot rewrite journal events or administer the registry.

The registry accepts only authenticated checkpoints that pass trust-manifest and signature verification. It enforces monotonicity:
- lower sequence or lower trust epoch/manifest sequence is rejected;
- same sequence with a different digest is a fork and is rejected;
- broken predecessor checkpoint linkage is rejected;
- wrong authority ID or journal generation is rejected;
- stale, retired or revoked signing-key checkpoints are rejected;
- registry state cannot be reset or lowered by the journal writer, Product Runtime or Product signer.

## 4. Binding revocation completion order

The following ordering is mandatory for any future revocation workflow:

1. Quiesce all signed-command ingress and drain or conclusively fence in-flight signed-command transactions, per DM-108.
2. Append the immutable revocation event to the independent journal and obtain durable acknowledgement.
3. Produce and verify a signed checkpoint for the exact resulting journal head.
4. Commit that checkpoint/head commitment to the independent monotonic registry and obtain its durable receipt.
5. Only after both the durable journal acknowledgement and independent registry receipt may the revocation be declared effective and the local one-way REVOKED projection be applied.
6. If any step fails after quiescence, keep signed-command ingress closed and reconcile idempotently. Never erase, rewrite, truncate or roll back the committed event.

If the registry is unavailable, its receipt is missing, or head freshness cannot be proven, the system must not report successful revocation or reopen affected signed-command ingress.

This is a strengthening of DM-108's event-first requirement, not a replacement for it. Journal event durability precedes checkpoint publication; local database projection follows the independent checkpoint receipt.

## 5. Restore and freshness verification

Before restore readiness, the verifier must:
1. Load the root trust anchor and verify the DM-109 trust manifest.
2. Verify checkpoint signature, authority ID, journal generation, trust epoch, manifest sequence and predecessor checkpoint linkage.
3. Independently query the monotonic registry for the latest committed checkpoint/head. A head supplied only by the journal, Product DB or restored backup is insufficient.
4. Verify every event from the trusted genesis/known anchor through that exact head: contiguous sequence, event IDs, canonical content and predecessor digests.
5. Reject missing suffixes, gaps, forks, duplicate IDs, changed content, stale checkpoints and any journal/registry mismatch.
6. Reconcile every post-marker revocation and prove rejection of pre-signed/unconsumed commands.
7. Bind readiness to the exact restore target, restore generation/marker, candidate release, trust epoch and latest authority head.

A valid signature or timestamp alone does not establish freshness. A historical checkpoint may be retained as evidence but cannot authorize current readiness. If the latest head cannot be independently discovered or fully verified, recovery fails closed.

## 6. Failure handling

| Condition | Mandatory behavior |
|---|---|
| Journal suffix missing or below registry head | Reject; keep recovery gate closed; preserve evidence. |
| Same sequence with different digest | Treat as fork/security incident; reject; never overwrite silently. |
| Sequence gap, predecessor mismatch or conflicting event ID | Reject and raise a security signal. |
| Valid signature but checkpoint is not registry's latest head | Reject as stale. |
| Registry unavailable or freshness uncertain | Fail closed; no restore readiness or signed-command ingress. |
| Journal append succeeds but checkpoint receipt fails | Keep ingress quiesced; retry/reconcile idempotently; do not declare revocation complete. |
| Registry appears rolled back or lost | Do not bootstrap from the journal under examination; invoke a separately approved registry recovery procedure. |
| Journal writer/storage administrator suspected compromised | Freeze readiness, preserve evidence and compare against independently retained checkpoint receipts. |
| Snapshot signer compromised | Suspend trust and re-anchor under DM-109; do not accept new checkpoints from the compromised key. |

No component may silently truncate, rebuild, re-sequence or rewrite history to make it appear consistent.

## 7. Separation of duties

- Journal writer can append but cannot alter/delete prior events, administer signing keys or reset registry state.
- Snapshot signer can read committed journal state and sign checkpoints but cannot mutate journal history or administer registry state.
- Registry accepts authenticated checkpoint commitments and enforces monotonicity; journal writer and Product Runtime cannot lower/reset it.
- Root trust administration follows DM-109.
- Product Runtime, Django workers and Product command signer have no journal, registry or recovery-gate administration privileges.

## 8. Retention, backup and observability

- Preserve journal events and checkpoint receipts under the approved B6 no-automatic-deletion policy.
- Back up journal and registry independently. A backup is not authoritative until reconciled against the latest independently retained head.
- Evidence records authority ID, journal generation, highest contiguous sequence, head/checkpoint digests, trust epoch, manifest sequence, durable receipt ID, verification result, restore marker and candidate release.
- Monitor sequence/checkpoint publication lag, journal-registry disagreement, failed append/receipt, signature failures, fork/gap detection, restore verification failures and registry availability.
- B7 thresholds and SLOs must be derived from measured workload; this contract invents no fixed thresholds.
- Never log private keys, credentials, raw command payloads or sensitive dumps.

## 9. Mandatory acceptance tests

Before B9 closure, isolated tests must prove:
1. Altered, deleted, reordered or inserted events fail chain verification.
2. Journal suffix truncation is detected against the independently retained latest head.
3. A correctly signed but older checkpoint is rejected for readiness.
4. Same sequence/different digest is rejected as a fork.
5. Sequence gaps, predecessor mismatch, conflicting event IDs and journal-generation rollback fail closed.
6. Journal writer and Product Runtime cannot reset/lower registry state; denied attempts are audited.
7. Registry unavailability during revocation keeps ingress quiesced and prevents completion acknowledgement.
8. Journal append followed by checkpoint publication failure is retried idempotently without declaring revocation complete.
9. Older Product DB/journal restore against a newer registry head reconciles every later revocation and rejects pre-signed commands.
10. Registry recovery cannot bootstrap itself from the journal being examined; independent recovery evidence is required.
11. Concurrent appends/retries produce one contiguous, non-forked sequence.
12. Signature, trust epoch, manifest sequence, latest-head freshness and restore-target binding are verified together with DM-108/DM-109 tests.
13. Retention, independent backups, role separation, audit completeness, access logs and secret redaction are verified.

## 10. Deferred choices

DM-110 does not select:
- concrete hash/signature algorithms or canonical serialization;
- whether the monotonic registry is a separately protected Recovery Gate component or an independent witness service;
- registry replication, quorum, durability acknowledgement and disaster-recovery topology;
- checkpoint cadence for non-revocation operational snapshots (the revocation checkpoint is synchronous before declaring revocation effective);
- event schema details, API/transport, storage technology or provider;
- operational SLOs, alert thresholds, retention measurements and named operators.

All later choices must satisfy this contract. Weakening contiguous ordering, independent head anchoring, tamper evidence, fail-closed freshness, separation of duties or the revocation completion order requires explicit owner re-approval.

## 11. Status

**DM-110 integrity and freshness architecture: APPROVED. Implementation: NOT AUTHORIZED. Mechanism/provider/topology selections: DEFERRED. B9: OPEN.**

No key or secret was generated/provisioned. No code, schema, SQL, migration, role/grant, deployment, restore, D4 or Feature Flag action was performed or authorized. Keep `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.
