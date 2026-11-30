# F1 Stage 8 — DM-111 Approved Contract: Disaster Recovery of the Independent Authority and Checkpoint Registry

**Date:** 2026-11-30  
**Status:** APPROVED BY OWNER — binding architecture baseline; implementation remains unauthorized.  
**Scope:** B9 recovery of the independent revocation authority's monotonic checkpoint registry and its continuity evidence. This proposal does not authorize implementation, provider selection, provisioning, key operations, restore, or production activity.

## 1. Problem statement

DM-108 established an independent append-only revocation journal and external fail-closed recovery gate. DM-109 established the offline root trust anchor and authority snapshot-signing trust hierarchy. DM-110 established predecessor-linked journal events, signed head checkpoints, and an independently retained monotonic checkpoint registry.

A remaining circularity exists if the registry itself is lost, corrupted, rolled back to an old backup, or administratively compromised. The registry cannot prove that its own restored state is current by consulting only the journal it is meant to independently attest. A valid signature, a locally retained backup, or a timestamp cannot establish that no later checkpoint was committed elsewhere.

## 2. Proposed owner-level invariants

### 2.1 Separate continuity evidence

- Maintain registry-continuity evidence outside the registry's own storage, backup, administrative and restore failure domains.
- The evidence records each accepted registry advancement: authority ID, journal generation, checkpoint sequence and digest, predecessor checkpoint reference, trust epoch, manifest sequence, registry generation, unique receipt ID and authenticated commit metadata.
- Continuity evidence is append-only and monotonic. Lower sequence/epoch, duplicate receipt with changed content, conflicting digest at the same sequence, broken predecessor linkage, or unknown authority/generation is rejected.
- A registry acknowledgement that permits revocation completion must be backed by durable continuity evidence. The exact atomic/transactional acknowledgement protocol is an implementation design item; no success may be reported if the independent evidence receipt is absent.
- Registry operators and journal writers cannot rewrite, delete, reset, or lower the continuity evidence.

### 2.2 Independent recovery quorum / witnesses

- Recovery must establish the latest accepted registry head from independently controlled evidence, not from the registry backup or journal alone.
- Use independently administered continuity witnesses or equivalent immutable evidence repositories in separate failure domains. No single registry administrator, journal writer, Product Runtime, Product signer, or snapshot signer may control all copies or approve recovery alone.
- A recovery decision must verify mutually consistent authenticated evidence and satisfy an explicitly approved quorum/independence policy.
- At the time DM-111 was approved, witness count/quorum was deferred. DM-113 subsequently resolved the Phase 1 rule as two independently administered Witness domains with both required (2-of-2); no degraded fallback is permitted. Storage technology, geography and replication topology remain implementation gates.

### 2.3 Restore and rebuild rules

- Treat every registry backup as an untrusted candidate until reconciled against the latest independently retained continuity evidence.
- Rebuild or restore only from a verified latest head. Validate authority identity, journal generation, registry generation, trust epoch, manifest sequence, checkpoint sequence/digest, predecessor links, receipt authenticity and witness consistency.
- A backup below the latest witnessed head is stale and must be advanced by replaying verified continuity evidence; it must never be accepted as current merely because its internal checks pass.
- A backup that is ahead of, conflicts with, or cannot be reconciled to independent evidence is quarantined. Do not merge, overwrite, resequence or choose one conflicting branch automatically.
- If the registry is unavailable, no continuity receipt can be obtained, witnesses disagree, or latestness cannot be proven, keep the recovery gate closed and signed-command ingress quiesced. Do not declare revocation completion.
- Restore the registry into a fenced/quarantined state. Only after independent verification and controlled release may it resume serving freshness decisions.

### 2.4 Catastrophic loss of continuity evidence

- If all independent continuity evidence is unavailable or its latest state cannot be established, there is no safe basis to claim that an old registry backup is current.
- The system must remain fail-closed. Do not bootstrap a replacement registry from the journal or an old backup under investigation.
- A separately governed emergency re-genesis may be considered only as a new authority generation with explicit root-controlled authorization, new immutable generation identity and signing-key identities, and mandatory invalidation of all prior-generation Product signing keys/commands. It must not claim uninterrupted continuity with the lost history.
- Before any such re-genesis, preserve all surviving evidence, establish whether a complete revocation history can be recovered, document residual uncertainty and obtain explicit owner/security approval. If safe invalidation and re-issuance cannot be proven, signed Product creation remains disabled.
- Exact emergency quorum, anchor custody, re-genesis procedure and customer/business impact policy are deferred and require separate approval before production use.

## 3. Recovery sequence (proposed)

1. Immediately close the external recovery gate and quiesce signed-command ingress; fence in-flight signed-command transactions.
2. Declare a registry continuity incident, preserve affected registry, backups, logs, witness receipts and operator audit evidence as immutable forensic material.
3. Identify the authority ID, journal generation, registry generation, last independently acknowledged continuity receipt and trust epoch/manifest sequence.
4. Authenticate the independent witnesses/evidence repositories using DM-109 trust; verify signatures, identity, purpose, monotonic sequence, predecessor linkage and non-conflicting head.
5. Establish the unique latest witnessed registry head. If no unique latest head can be proven, stop and remain closed.
6. Restore/rebuild a quarantined registry from a known-good base and replay only authenticated, contiguous continuity records to the witnessed head. Never invent missing sequence numbers or rewrite history.
7. Independently verify the rebuilt registry against the complete journal through the exact DM-110 head, including all post-marker revocations and pre-signed/unconsumed command rejection.
8. Verify the exact restore target, registry generation, release, trust epoch, manifest sequence, journal head and witness receipt set; obtain independent recovery approvals.
9. Re-open the recovery gate and signed-command ingress only after all evidence and acceptance tests pass. Record a signed recovery attestation and preserve it outside the recovered registry.

## 4. Separation of duties

- Registry service: enforce monotonic checkpoint acceptance; no unilateral recovery or evidence deletion.
- Continuity witness/evidence custodians: independently retain and attest accepted registry advancements; cannot alter journal events or Product keys.
- Journal writers: append-only journal permission; no registry or witness administration.
- Snapshot signers: sign committed checkpoints only; no registry or witness administration.
- Root custodians: authorize trust-generation changes under DM-109; cannot unilaterally reconstruct missing history.
- Recovery approvers: independently review evidence and authorize release; cannot be the sole administrators of registry and all witnesses.
- Product Runtime, Django workers and Product command signer: no access to registry/witness administration or recovery controls.

## 5. Required isolated acceptance tests

Before B9 closure, prove at minimum:
1. Restore of a registry backup older than the latest witness receipt is detected and advanced only from verified evidence.
2. Registry backup with a forged, missing, duplicated or altered receipt is rejected.
3. Same sequence with a different checkpoint digest is detected as a fork.
4. Witness disagreement, witness unavailability, stale witness data and quorum failure keep the gate closed.
5. Registry administrator cannot roll back or erase independent continuity evidence.
6. Journal writer, Product Runtime and Product signer cannot administer registry or witnesses.
7. Registry loss followed by recovery preserves every committed revocation and rejects pre-signed/unconsumed commands.
8. A registry acknowledgement without durable independent continuity evidence cannot complete revocation.
9. Partial witness publication, timeout and retry are idempotent and never create two accepted heads.
10. Rebuild cannot self-bootstrap from the journal or backup being examined.
11. Total continuity-evidence loss does not permit silent rollback; emergency re-genesis requires new generation identity and invalidation of prior keys/commands.
12. Recovery attestation binds exact registry generation, target, release, trust epoch, manifest sequence, journal head and evidence receipts.
13. Audit, retention, backup independence, access controls, secret redaction and operator separation pass.

## 6. Deferred choices

At the time of DM-111 approval, the following implementation/operational choices were deferred (witness count/quorum is now resolved by DM-113):
- witness count, quorum threshold or independent custodian model;
- whether witnesses are separate services, immutable object stores, hardware-backed append-only systems, or a combination;
- replication, geographic distribution, durability acknowledgement and disaster-recovery topology;
- precise atomic protocol linking registry commit and witness receipt;
- cryptographic algorithms, canonical serialization, receipt format or transport;
- emergency re-genesis quorum, recovery anchors and approval roster;
- RTO/RPO, SLOs, alert thresholds, named operators or provider.

All selections must preserve independence, monotonicity, tamper evidence, no self-bootstrap, fail-closed recovery and separation of duties. Weakening these invariants requires explicit owner re-approval.

## 7. Status and authority boundary

**DM-111 APPROVED BY OWNER — binding architecture invariants.** This contract extends DM-108/DM-109/DM-110 for registry continuity and disaster recovery. B9 remains OPEN pending implementation and isolated proof. If approved, it will establish architecture invariants only; implementation, provider selection, key ceremonies, infrastructure, restore and production actions remain separately gated.

Keep `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`. No code, schema, SQL, migration, role/grant, key/secret, deployment, restore or D4 action is authorized by this proposal.


## 8. DM-113 approved witness acceptance rule

For Phase 1, the previously deferred witness count/quorum is resolved by DM-113: require **two independently administered Witness domains and both receipts (2-of-2)** for every accepted Registry advancement. Both PREPARED receipts precede Registry CAS; both COMMITTED receipts follow verification of the same Registry commit receipt. No single-witness fallback or majority/degraded mode is allowed. If either Witness is unavailable or permanently lost, remain fail-closed until that exact witness history is independently restored; never manufacture a missing receipt. If safe restoration is impossible, the affected authority generation cannot resume readiness; any new generation/re-genesis follows DM-109/DM-111 and separate approval.

This refinement supersedes the earlier statement that witness count/quorum was undecided. Other provider, storage, geography, cryptographic and operational choices remain gated.
