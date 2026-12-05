# F1 Stage 8 — B9 Phase B Registry Continuity, Backup Reconciliation and Recovery Interfaces

**Status:** Phase B design supplement — proposed, provider-neutral, not independently approved.  
**Review finding:** PB-04.  
**Parents:** DM-110 journal integrity/freshness; DM-111 Registry disaster recovery; DM-112 hybrid topology; DM-113 two-Witness commit/reconciliation protocol; DM-115 Witness independence; DM-116 acceptance baseline.  
**Scope:** continuity evidence records, authenticated lookup, Registry backup reconciliation, quarantine/rebuild, Witness loss handling and authority-generation disable/re-genesis boundary.  
**Not authorized:** implementation, code, SQL/schema/migrations, roles/grants, provider selection, credentials/keys/secrets, infrastructure, Staging/Production access, restore, D4, deployment or Feature Flag changes.  
**Feature flag:** CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0 — MUST remain OFF.

## 1. Governing invariants and identity boundaries

This supplement decomposes DM-111/112/113/115. It does not change the approved two-of-two Witness rule or the revocation order.

1. The Registry is not authoritative about its own restored freshness. A Registry backup, Registry database, journal, Product DB, timestamp or one Witness alone cannot establish the latest accepted Registry head.
2. Every accepted Registry advancement has one exact immutable request, one Registry CAS receipt and matching PREPARED plus COMMITTED evidence from each of the two independently administered Witnesses.
3. Final advancement success requires both Witnesses' matching COMMITTED evidence. A Registry commit without both Witness COMMITTED receipts is unresolved, not accepted completion.
4. Both Witness histories must be independently authenticated, monotonic, append-only and mutually consistent. No 1-of-2 fallback or synthetic receipt is permitted.
5. Registry restore/rebuild occurs in a fenced quarantine state. No restored Registry may answer freshness or readiness queries until exact continuity is proven and a separately authorized release is recorded.
6. Journal verification proves the checkpoint's event history and exact head; it does not bootstrap or replace missing Registry/Witness continuity evidence.
7. Authority generation, journal generation, Registry generation, Witness identity/history generation and service/restore incarnation are distinct identities. None may be silently inferred, lowered, reused or substituted.
8. Temporary unavailability is not permanent loss; a timeout is not proof of absence, failure, or permanent loss. Unknown outcomes remain unresolved.
9. If exact two-Witness continuity cannot be established, the affected authority generation remains disabled. A new generation/re-genesis is a separate DM-111 process requiring explicit owner/security approval and invalidation of all prior-generation Product keys and commands.

## 2. Continuity evidence model

### 2.1 Accepted advancement continuity record

Each Witness maintains its own append-only continuity history. The lifecycle is represented by separate immutable records, never by mutating a PREPARED record into COMMITTED:

- A WITNESS_PREPARED record is appended when that Witness durably accepts the exact immutable DM-113 advancement request. It binds protocol version, witness_id, witness_history_generation, monotonic witness_record_sequence, authority_id/generation, journal_generation, Registry generation, advancement_id, canonical_request_digest, trust_epoch, manifest_sequence, predecessor/candidate checkpoint sequence and digest, candidate journal-head sequence/digest, its own PREPARED receipt ID/digest, predecessor continuity-record sequence/digest and resulting record digest.
- A WITNESS_COMMITTED record is appended only after that Witness independently verifies the exact Registry COMMITTED receipt against its matching PREPARED record. It binds the same immutable advancement tuple, the exact Registry receipt ID/digest and durable commit reference, its own COMMITTED receipt ID/digest, the PREPARED receipt ID/digest, predecessor continuity-record sequence/digest and resulting record digest.
- A Registry receipt observed after CAS but before Witness finalization remains an independently authenticated unresolved artifact. It must be queryable/reconcilable by the original advancement_id; it is not represented as a fabricated WITNESS_COMMITTED record.
- Every record also binds authenticated issuer identity, verification metadata and audit references.

The two Witness histories have distinct witness IDs, record sequences, receipt identities and independently controlled storage/audit chains. Their record digests need not be equal; the verifier compares the exact logical advancement tuple and Registry receipt digest across both histories. One Witness's receipt must never be copied or relabelled as the other Witness's receipt.

### 2.2 Continuity head

Each Witness exposes an authenticated monotonic continuity head binding:

- witness_id and witness_history_generation;
- authority_id and authority_generation;
- Registry generation;
- highest contiguous continuity-record sequence, including unresolved PREPARED records;
- exact terminal continuity-record digest;
- latest fully COMMITTED advancement_id and canonical request digest;
- latest accepted checkpoint sequence/digest and journal head sequence/digest;
- trust_epoch and manifest_sequence;
- protocol version and authenticated head evidence.

A timestamp is audit metadata only. It cannot establish ordering, freshness or completeness. A head response must be authenticated, fresh under the approved Witness control plane and bound to the queried authority/generation. Cached, restored or unauthenticated head values are not authoritative.

### 2.3 Registry advancement receipt chain

The Registry's durable commit receipt binds the same advancement identity and exact predecessor/candidate tuple required by DM-113. The receipt is independently retained by both Witnesses as part of their PREPARED-to-COMMITTED evidence chain.

The Registry's own backup is not the sole copy of its receipt. The continuity evidence must permit an independent verifier to identify every Registry advancement that reached two-Witness COMMITTED, detect missing/duplicated/conflicting receipts and determine the unique latest accepted head.

### 2.4 Authenticated lookup and absence evidence

The following logical lookups are required:

- **lookup_advancement(advancement_id):** returns the exact immutable request and all available PREPARED/Registry/COMMITTED evidence for that ID, or an authenticated absence result bound to the queried authority/generation and the responding system's current monotonic head.
- **get_continuity_head(authority_id, authority_generation):** returns the current Witness continuity head described above.
- **get_continuity_range(start_sequence, end_sequence, expected_head):** returns the exact contiguous record range and verifiable predecessor linkage terminating at the expected head.
- **verify_registry_backup(candidate_identity, candidate_head):** evaluates the candidate Registry state against both independently retrieved Witness histories and exact Registry receipts; it does not mutate or release the candidate.
- **get_recovery_operation(recovery_id):** returns immutable recovery request, quarantine state, evidence digests and durable recovery receipts.

A 404, empty cache, timeout, unavailable Witness or caller-assembled log excerpt is not proof of absence. An authenticated absence result is valid only from the authoritative service for the exact authority/generation and must include the service's current monotonic head. If either Witness cannot provide authenticated current evidence, recovery remains blocked.

## 3. Recovery identity and states

A Registry recovery operation is created once with a stable recovery_id and canonical request digest. It binds:

- authority_id and authority_generation;
- journal_generation and Registry generation;
- exact candidate backup identity/digest and restore marker;
- candidate Registry head and backup timestamp as non-authoritative audit metadata;
- both Witness identities/history generations and the independently discovered continuity heads;
- latest accepted advancement_id, checkpoint head and trust state;
- target Registry identity and isolated recovery target;
- expected predecessor and evidence digests;
- authenticated initiator, independent approver references and request digest.

The recovery operation state is one of:

- **NORMAL:** Registry has passed the last authorized continuity verification and may serve the approved freshness interface.
- **QUARANTINED:** Registry is unavailable for freshness/readiness decisions; candidate backup or rebuilt state is under verification.
- **REBUILDING:** an isolated candidate is being reconstructed from a verified base and authenticated continuity records; it cannot serve production decisions.
- **VERIFIED:** exact Registry history/head has been independently reconciled to both Witnesses and the journal; still not released.
- **BLOCKED:** continuity, trust, evidence or generation is contradictory, incomplete or uncertain.
- **DISABLED_GENERATION:** the authority generation cannot resume signed-command readiness because exact continuity cannot be proven.

Only the separately controlled Registry/Recovery Gate recovery authority can change these states. A Product DB projection or restored Registry row cannot release quarantine.

## 4. Backup reconciliation decision rules

A candidate backup is compared against the independently authenticated latest continuity head from **both** Witnesses, the exact Registry receipts, current trust state and the journal history.

| Candidate condition | Required disposition |
|---|---|
| Backup head exactly matches both Witnesses' latest committed head and all receipt chains | Continue full history, trust and journal verification; candidate remains quarantined until release |
| Backup is behind a unique, matching two-Witness committed head | Rebuild/replay only the exact authenticated Registry advancement records and Registry receipts to that head; never infer missing commits from journal events alone |
| Backup contains a Registry commit with no matching COMMITTED receipt from both Witnesses | Treat the advancement as unresolved; preserve evidence and reconcile the original advancement_id; do not declare it accepted or silently discard/rollback it |
| One Witness is ahead of the Registry backup and the other is unavailable or disagrees | Quarantine; no unique latest head can be proven |
| Both Witnesses agree on a later committed head but backup is older | Candidate may be advanced only by replaying the complete verified continuity sequence and then verifying the exact journal head |
| Backup is ahead of both Witnesses with no matching two-Witness COMMITTED evidence | Quarantine as unacknowledged/unknown Registry state; resolve the original operation through DM-113; no automatic truncation or acceptance |
| Same sequence has different digest, predecessor mismatch, gap, duplicate ID with changed content, generation mismatch or fork | BLOCKED; preserve forensic evidence; no automatic merge or winner selection |
| Witness histories disagree or either latest head cannot be authenticated | BLOCKED; no 1-of-2 acceptance |
| All independent continuity evidence is unavailable or irrecoverably unprovable | DISABLED_GENERATION; no self-bootstrap from Registry, journal, backup or Product DB |

A Registry commit with missing Witness finalization is not converted into a failed operation by elapsed time. If Registry committed, DM-113 requires reconciliation of that exact advancement; it cannot be aborted or replaced by a new advancement_id.

## 5. Quarantine, rebuild and exact-history verification

### 5.1 Quarantine entry

On suspected Registry loss, rollback, corruption, compromise or restore:

1. Close the external Recovery Gate and quiesce/fence signed-command ingress under PB-01.
2. Assign a stable recovery_id and capture the exact target, backup identity/digest and restore marker.
3. Preserve the affected Registry, all candidate backups, logs, receipts, Witness evidence and operator audit records as forensic evidence.
4. Mark the Registry candidate QUARANTINED and prevent it from answering current-head, checkpoint-acceptance or readiness queries.
5. Discover current Root/ERA trust and monotonic trust epoch/manifest sequence independently; reject trust state sourced only from the candidate Registry or backup.
6. Query both Witnesses independently for current heads and complete continuity ranges.

No operator may delete the suspect Registry or its evidence to simplify recovery.

### 5.2 Establish the unique witnessed head

The verifier must establish that both Witnesses:

- identify the same authority_id, authority_generation, journal_generation and Registry generation;
- have independently valid identities and current trust/purpose;
- provide contiguous, append-only continuity histories with valid predecessor linkage;
- agree on every fully committed advancement and exact Registry receipt digest;
- agree on the latest accepted checkpoint sequence/digest, journal head sequence/digest, trust epoch and manifest sequence;
- contain no unresolved advancement that could change the accepted head.

If either Witness is unavailable, stale, rolled back, contradictory or cannot prove completeness, stop. Do not choose the available Witness as the winner.

### 5.3 Rebuild from a known-good base

Only after the unique two-Witness head is established:

1. Select a known-good Registry base whose authority/generation and predecessor head are independently verified.
2. Restore it into an isolated, fenced candidate; preserve its original backup unchanged.
3. Replay only authenticated, contiguous Registry advancement records and exact Registry commit receipts retained by both Witnesses.
4. Do not generate replacement receipt IDs, change advancement IDs, resequence history, invent predecessor links or infer Registry commits from journal contents.
5. Reconcile any Registry commit that was in flight at the failure point using the original DM-113 request and authenticated Registry/Witness lookups.
6. Verify the rebuilt Registry's complete history and terminal head against both Witnesses.
7. Verify the exact journal range from the trusted anchor through the terminal head under DM-109/110, including contiguous event history, checkpoint binding and all revocations.
8. Verify current trust epoch/manifest sequence, Registry generation, authority generation and all post-marker revocations.
9. Record an immutable recovery attestation binding the candidate Registry digest, target, restore marker, both Witness head digests, exact journal head, trust state and recovery_id.

A new service or storage incarnation may be recorded as recovery metadata, but it must not silently change authority_generation, journal_generation, Registry generation or Witness history generation. Any logical generation transition requires its own separately authorized procedure.

### 5.4 Verification is not release

VERIFIED means the evidence bundle proves exact continuity. It does not itself authorize the Registry to serve readiness decisions or signed-command ingress to reopen. Release requires a separate authenticated Recovery Gate policy decision bound to the exact target, Registry generation, candidate release, trust state, latest head and recovery attestation, consistent with PB-01/PB-07.

## 6. Witness unavailability, loss and recovery

### 6.1 Temporary unavailability

A Witness outage, timeout or lost response is temporary/unknown until independently resolved; elapsed time alone cannot classify permanent loss. Keep the operation pending, retain the original advancement_id/recovery_id, retry authenticated lookup and preserve the gate-closed state. No new Witness identity or 1-of-2 fallback is allowed.

### 6.2 Suspected compromise or rollback

Quarantine the affected Witness evidence domain, close the Recovery Gate and preserve its history. Do not accept the other Witness alone. Investigate the common-mode dependency register under DM-115 and verify the surviving evidence independently. The authority generation remains blocked until the exact history of both Witnesses is restored and independently verified.

### 6.3 Restore of one Witness

A lost Witness may be restored only to its exact prior witness_id and witness_history_generation from independently verified evidence that proves its complete history and latest head. The surviving Witness may help identify matching advancement IDs and expected digests but cannot supply or impersonate the lost Witness's receipts. The restored Witness must independently authenticate its own restored history and demonstrate matching logical continuity before it resumes participation.

If exact history cannot be proven, the two-Witness requirement is not satisfied and the authority generation remains disabled.

### 6.4 Permanent loss of one or both Witness histories

If one Witness history is permanently lost and no independent evidence can restore that exact history, no replacement Witness may be silently paired with the survivor. If both histories are lost or cannot be reconciled, there is no valid continuity basis. In either case, the affected authority generation remains disabled.

A separately approved new authority generation/re-genesis may be considered only under DM-111/DM-109/DM-114, with new immutable generation and key identities, explicit invalidation of all prior-generation Product signing keys and commands, preserved forensic evidence, documented residual uncertainty and explicit owner/security approval. This design does not authorize that procedure.

## 7. Recovery operation retry and error semantics

- Same recovery_id plus same canonical request digest returns the original durable recovery state and receipts.
- Same recovery_id plus different digest is a permanent conflict; no mutation.
- A lost response after quarantine/rebuild/verification/release is reconciled by querying the original recovery_id.
- Unknown Registry or Witness outcome remains pending or BLOCKED; never infer absence from timeout.
- Conflicting Witness heads, altered receipt, stale trust, incomplete range, fork or ambiguous generation moves the operation to BLOCKED.
- A verified recovery cannot be silently downgraded to an older head or released for a different target.
- Any new revocation, trust transition, Registry advancement or restore marker change invalidates a pending release decision and requires fresh reconciliation.

## 8. Mandatory isolated acceptance tests

Before B9 closure, isolated tests must prove:

1. A Registry backup behind both Witnesses is detected and advanced only from exact authenticated continuity records.
2. A Registry backup ahead of the Witnesses without matching two-Witness COMMITTED evidence is quarantined and never accepted as current.
3. A Registry commit with only one or zero Witness COMMITTED receipts remains unresolved and blocks later advancement/readiness.
4. Each Witness's history is independently authenticated; one Witness's receipt cannot be copied, relabelled or used as the other's.
5. Missing, forged, duplicated, altered, stale or conflicting continuity receipts are rejected.
6. Same sequence/different digest, predecessor mismatch, gaps, duplicate advancement IDs with changed content and generation rollback are detected.
7. Authenticated lookup distinguishes exact presence/absence; 404, timeout and stale cache do not prove absence.
8. Witness disagreement or unavailability keeps the gate closed; no 1-of-2 fallback.
9. A single Witness admin/control plane cannot alter the other Witness history, Registry state or Recovery Gate policy, consistent with DM-115.
10. A quarantined Registry cannot answer freshness/readiness queries before explicit release.
11. Rebuild from an older backup replays only verified Registry receipts and preserves exact history without fabricated sequence/receipt IDs.
12. Journal verification confirms the exact event chain through the witnessed checkpoint head but cannot bootstrap missing Registry/Witness evidence.
13. Crash/retry at every recovery boundary is idempotent under the same recovery_id; unknown outcomes remain unresolved.
14. Exact restoration of one Witness preserves its own identity/history; the other Witness is never treated as a substitute.
15. Permanent loss of exact Witness history disables the authority generation; no silent re-pairing or re-genesis occurs.
16. A successful recovery attestation is target-, marker-, release-, generation-, trust- and head-bound and does not itself reopen ingress.
17. Audit, retention, forensic preservation, operator separation and secret redaction are verified.

## 9. PB-04 closure criteria and traceability

PB-04 can be considered design-complete only after independent review confirms:

- continuity record/head and Registry receipt evidence fields are complete and consistent with DM-113;
- authenticated lookup, absence, range-completeness and latest-head semantics are explicit for Registry and both Witnesses;
- backup reconciliation covers older, equal, ahead, forked and ambiguous candidates;
- Registry quarantine, exact-history rebuild, independent journal verification and separate release are distinct operations;
- temporary outage, compromised Witness, exact-history restore and permanent loss have non-overlapping outcomes;
- no 1-of-2 fallback, self-bootstrap, synthetic receipt, automatic truncation or silent re-genesis exists;
- authority, journal, Registry and Witness generations are not conflated;
- all operations have stable identities, durable receipts and unknown-outcome retry semantics;
- acceptance tests map to each invariant and independent review finds no conflict with DM-110/111/112/113/115/116.

**Current disposition:** proposed provider-neutral design draft only. PB-04, Phase B and B9 remain OPEN until independent review and cross-contract reconciliation. This does not authorize Phase C/D or operational recovery.

## 10. Explicit non-authorization

No code, schema, SQL, migration, role/grant, provider, algorithm, credential, key/secret, infrastructure, Staging/Production access, restore, D4, deployment or Feature Flag action is authorized by this document.

CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0 MUST remain OFF. B9 remains OPEN.
