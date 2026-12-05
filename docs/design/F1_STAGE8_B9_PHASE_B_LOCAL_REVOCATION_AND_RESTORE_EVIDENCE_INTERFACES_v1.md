# F1 Stage 8 — B9 Phase B Local Revocation Projection and Restore-Evidence Interfaces

**Status:** Phase B design supplement — proposed, provider-neutral, not independently approved.  
**Review finding:** PB-05.  
**Parents:** DM-108 independent revocation authority; DM-109 trust bootstrap; DM-110 journal integrity/freshness; DM-113 Registry/Witness protocol; DM-116 acceptance baseline; B5 signer-custody baseline.  
**Scope:** one-way local key-revocation projection, signer-disablement evidence, partial-failure reconciliation, restore evidence bundle and zero-write rejection proof.  
**Not authorized:** implementation, code, SQL/schema/migrations, roles/grants, provider selection, credentials/keys/secrets, infrastructure, Staging/Production access, restore, D4, deployment or Feature Flag changes.  
**Feature flag:** CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0 — MUST remain OFF.

## 1. Source-of-truth and ordering invariants

1. The independent Revocation Authority journal is the source of truth for revocation events and freshness. The Product database key registry and key_audit_log are local enforcement/audit projections only.
2. A local projection may be applied only after the exact revocation event is durably appended, its checkpoint is verified for that exact journal head, the Registry advancement is committed, and both Witnesses have matching durable COMMITTED receipts under DM-113.
3. The local key transition is one-way: ACTIVE, RETIRING or RETIRED may become REVOKED; REVOKED never returns to another status. Revocation dominates restored status.
4. The Runtime DB identity, Django Web Workers and Product signer cannot administer the local key registry or key_audit_log. Projection uses the existing separately controlled key-administration boundary; this design authorizes no new role, grant, direct DML path or schema.
5. The projection must be idempotent by the original external event identity and exact receipt digest. Partial local failure never causes the external event to be rolled back or deleted.
6. A successful local database status change alone is insufficient. The verifier must also prove the dedicated signer can no longer use the revoked key's private seed for new signatures.
7. Restore evidence is bound to one exact target, restore marker/generation, candidate release, trust state, authority head and evidence digest. Evidence for one target or release cannot authorize another.
8. A rejected pre-signed/unconsumed command must produce zero domain, history, command-ledger, nonce-ledger and outcome writes. Logs alone are not proof of zero writes.
9. No local Product DB state, restored backup, local audit sequence or signer response can override a newer independent authority revocation or freshness state.

## 2. Local projection identity and evidence records

### 2.1 Projection request

The reconciliation coordinator creates one immutable projection request after verifying the exact external revocation evidence. It binds:

- protocol version and immutable projection_id;
- authority_id, authority_generation and journal_generation;
- event_id, event_sequence and canonical event/request digest;
- exact authority receipt ID/digest;
- checkpoint_id, checkpoint sequence/digest and exact journal-head sequence/digest;
- Registry generation and exact Registry commit receipt digest;
- both Witness identities and matching PREPARED/COMMITTED receipt IDs/digests;
- immutable revoked key_id and approved key purpose;
- exact local database/cluster target identity;
- restore_generation and restore_marker when operating on a restore target;
- authenticated coordinator identity, authorization context and request digest.

The caller cannot substitute a key display name, a different event, a different authority generation or a newer/older local key row. The projection identity is stable across retries.

### 2.2 Local projection receipt

The local key-administration boundary returns a durable projection receipt binding:

- projection_id and canonical request digest;
- authority_id/generation, journal_generation and event_id/sequence;
- authority receipt, checkpoint and Registry/Witness evidence digests;
- immutable key_id and prior observed local status;
- resulting local status (REVOKED) and local key identity;
- exact append-only key_audit_log evidence identity/digest;
- local transaction/commit reference and target database identity;
- authenticated key-administration issuer identity and protocol version.

The local receipt is audit/projection evidence only. It cannot replace the independent authority receipt or Witness evidence.

### 2.3 Audit mapping

The local append-only audit evidence must preserve an unambiguous mapping from the external event to the local key transition:

- external authority/generation and journal generation;
- external event_id, sequence and receipt digest;
- checkpoint/head and Registry/Witness evidence digests;
- immutable local key_id;
- prior and resulting status;
- projection_id and local audit record identity;
- target identity and restore generation/marker where applicable;
- authenticated actor/coordinator and verification result.

No private seed, secret share, password, credential, raw signed envelope or unnecessary Product payload is included. Local timestamps are audit metadata and do not establish authority ordering.

## 3. Logical projection operations

### 3.1 verify_external_revocation_evidence

**Caller:** authorized reconciliation coordinator/verifier.  
**Input:** immutable event, authority receipt, exact checkpoint, Registry receipt, both Witness PREPARED/COMMITTED receipt chains and current accepted trust state.  
**Result:** authenticated verification outcome bound to all evidence digests and the exact key_id.

The operation rejects wrong authority/generation, stale trust epoch/manifest sequence, event/checkpoint head mismatch, missing or conflicting Registry receipt, either missing Witness COMMITTED receipt, wrong key purpose, malformed event, revoked/retired authority signer, fork or unavailable current-head evidence. A signature or journal hash chain without current Registry/Witness freshness is insufficient.

### 3.2 apply_local_revocation_projection

**Caller:** dedicated reconciliation coordinator through the existing key-administration boundary.  
**Input:** verified immutable projection request and authorization context.  
**Preconditions:** all external evidence is current and verified; exact target is known; ingress remains closed/quiesced; request identity is stable.

**Atomic local effect:** enforce the terminal REVOKED status for the exact key and append the matching key_audit_log evidence in one local transaction under the existing append-only controls. No direct Runtime/Django DML is allowed.

**Idempotency and conflict rules:**
- Same projection_id and same digest returns the original receipt.
- Same projection_id with a different digest is a permanent conflict.
- Same external event_id/sequence and same key/evidence against an already completed projection returns the original result.
- If the key is already REVOKED with the exact matching external event evidence, treat it as already applied and return the matching receipt.
- If the key is REVOKED but its local audit evidence is missing, mismatched or points to a different event, do not infer success; record a reconciliation conflict and keep ingress closed.
- If the key row is missing, do not treat absence as successful revocation. Preserve the external event and keep ingress closed until the separately authorized key-administration recovery path can establish an auditable terminal local projection.
- If the local status is ACTIVE, RETIRING or RETIRED, transition only to REVOKED. No transition out of REVOKED is permitted.

The local database transaction either commits both the key status and matching audit evidence or commits neither. A lost response is reconciled by projection_id and exact event identity; never create a new event to retry the same revocation.

### 3.3 get_local_projection

Authenticated lookup by projection_id and/or authority_id + generation + event_id returns the exact local key row, terminal status, matching audit evidence and local receipt, or a target-bound authenticated absence/conflict result. An empty cache, timeout, unauthenticated 404 or query against a different restore target is not proof of absence.

### 3.4 verify_signer_key_disabled

The verifier obtains independent evidence that the dedicated Product signer cannot use the revoked private key for any new signing request. This is distinct from database rejection of commands signed by that key.

The evidence must bind:
- signer service identity and deployment/configuration generation;
- immutable revoked key_id and key purpose;
- signer-side denial/disabled state for that key;
- protected seed retrieval/use boundary and the fact that the revoked key cannot be selected for signing;
- authenticated signer response or independently verifiable control-plane evidence;
- audit reference and evidence digest.

The signer must fail closed for a revoked key ID. Removing a database public-key row, hiding a key in application configuration, or relying only on secret deletion is not sufficient proof. The verifier must also prove that Web Workers and Runtime DB identities cannot read or use the private seed, consistent with B5. This interface does not choose a Secret Manager or authorize changes to the signer.

## 4. Partial failure and reconciliation

| Failure | Required behavior |
|---|---|
| External event committed; local projection not started | Keep ingress closed; retry the same event/projection request |
| Local key status and audit transaction fails | Roll back both local effects; retain external event; retry same projection_id |
| Local transaction commits; response is lost | Query exact projection_id; verify matching key status and audit receipt |
| Key is REVOKED with matching event evidence | Return original projection receipt; no duplicate transition |
| Key is REVOKED with missing/conflicting audit mapping | BLOCKED; do not infer success or alter history |
| Key row is absent | BLOCKED; absence is not equivalent to a durable revocation projection |
| Signer disablement cannot be proven | BLOCKED; no readiness authorization |
| Newer external revocation/head appears during reconciliation | Invalidate prior evidence and reconcile through the newer exact head |
| Target/restore marker/release changes | Discard readiness eligibility; rebuild evidence for the new exact target |
| Authority, Registry, either Witness or current trust state unavailable | Keep gate closed; do not apply a speculative projection or claim completion |

The external revocation event is never undone to make local state appear consistent. Reconciliation preserves all original IDs and evidence. No timeout, operator assertion or manual key-row edit can complete the operation.

## 5. Restore evidence bundle

### 5.1 Immutable target identity

A restore evidence bundle is created for one exact isolated target and binds:

- protocol version and immutable restore_evidence_id;
- target database/cluster identity and environment classification;
- restore_generation and immutable restore_marker/PITR reference;
- candidate release identity and exact source commit/build digest;
- PostgreSQL major/minor and relevant extension/version tuple;
- Installer package/version and manifest digest where applicable;
- Feature Flag state, which must remain OFF throughout rehearsal;
- authenticated recovery coordinator and independent reviewer references;
- canonical bundle digest.

A restore marker or candidate release change creates a new evidence identity. No evidence can be transferred to another target.

### 5.2 Independent authority and trust evidence

The bundle includes authenticated references/digests for:

- current Root/ERA accepted trust state, trust_epoch and manifest_sequence;
- authority_id, authority_generation and journal_generation;
- latest independently verified journal head sequence/digest;
- checkpoint identity/sequence/digest for that exact head;
- Registry generation and durable commit receipt;
- both Witness identities/history generations and matching latest COMMITTED evidence;
- continuity and freshness verification results;
- the exact post-marker revocation event set applied to the target.

The bundle must prove that the authority head is current at verification time, not merely that a historical snapshot signature is valid. Cached data or the restored Product DB is not an independent freshness source.

### 5.3 Per-key projection and signer evidence

For every revocation that is effective at the verified authority head, the bundle records:

- immutable key_id and purpose;
- event_id, sequence and authority receipt digest;
- checkpoint/head and Registry/Witness evidence digests;
- projection_id and local key-administration receipt;
- local key status REVOKED and matching append-only key_audit_log evidence;
- signer service identity/generation and proof that the key cannot be used for new signatures;
- verification result and any reconciliation exception.

The verifier must reconcile the complete authoritative revoked-key set against the target. A missing key row, missing audit event, mismatched event mapping, active key or usable signer seed is a stop condition, not an item to silently skip.

### 5.4 Database and Installer integrity evidence

The bundle records applicable observed results for:

- Installer v5 verification and exact manifest/checksum state;
- strict privilege census and Runtime/Verifier/Signer role boundaries;
- role ownership, memberships and cluster-global reconciliation evidence;
- append-only key audit and security-ledger protections;
- relevant constraints, triggers and migration/schema state;
- command replay/nonce invariants and database integrity checks;
- exact test names, test-run identity, database backend and result.

A migration-apply result, local-only test or synthetic fixture is not substituted for the required real migrated-schema/isolated restore proof. Test scope and skipped tests must be reported explicitly.

## 6. Zero-write proof for rejected pre-signed/unconsumed commands

The test must use synthetic keys and a command signed before the revocation marker but not yet consumed. After the exact revocation is reconciled into the isolated target:

1. Capture target-bound before-state evidence for Product rows, Product revision/history rows, command ledger, nonce ledger and command outcome records, scoped to the test command and relevant aggregate.
2. Submit the pre-signed/unconsumed command through the real command execution boundary using the revoked key.
3. Verify rejection at the authoritative verification/execution boundary, not merely an HTTP response or Django form check.
4. Capture after-state evidence from the database and compare exact scoped identities/counts/digests.
5. Prove there are zero new Product, history, command-ledger, nonce-ledger or outcome writes attributable to the rejected command.
6. Preserve the command ID, nonce, key ID, target identity, before/after evidence digests and rejection result without storing the private seed or unnecessary payload.
7. Repeat under the relevant retry/concurrency conditions required by the acceptance plan; rejection must not create partial effects.

A log line saying “rejected”, a raised exception without database-state comparison, or a test that never reaches the actual database function is insufficient. The exact instrumentation/proof mechanism is an implementation/test design item and must not weaken the zero-write invariant.

## 7. Restore evidence verification and handoff

The verifier must reject the bundle if any target, marker, release, authority generation, trust epoch, manifest sequence, journal head, checkpoint, Registry/Witness receipt, revoked-key set, local projection, signer-disablement or Installer/privilege evidence is missing, stale or inconsistent.

A valid bundle produces a durable verification result bound to restore_evidence_id and the exact bundle digest. It is submitted to the external Recovery Gate together with the other required PB-01/PB-04 evidence. It does not itself open ingress. The Recovery Gate must independently evaluate current readiness and issue a separate target-bound authorization under PB-07.

If any binding changes, a new revocation arrives, trust/head freshness changes, a new restore starts or the candidate release changes, the previous verification is invalidated and must not be replayed.

## 8. Mandatory isolated acceptance tests

Before B9 closure, isolated tests must prove:

1. External revocation evidence is rejected unless journal receipt, exact checkpoint, Registry commit and both Witness COMMITTED receipts are current and matching.
2. Projection uses the existing key-administration boundary; Runtime/Django identities cannot apply or alter it.
3. ACTIVE, RETIRING and RETIRED local keys transition to REVOKED; REVOKED cannot transition back.
4. Local key status and matching append-only audit evidence commit atomically.
5. Same projection retry is idempotent; same ID/different digest is rejected.
6. Lost local commit response is reconciled by the original projection_id.
7. Already-REVOKED with matching event is a no-op; missing/mismatched audit evidence blocks completion.
8. Missing local key row does not count as successful projection.
9. Signer refuses all new signing use of the revoked key and Web/Runtime identities cannot access its seed.
10. External event remains authoritative after any local failure; no local rollback can erase it.
11. Restored ACTIVE/RETIRING/RETIRED status is overridden by every post-marker authoritative revocation.
12. Restore bundle binds exact target, restore marker/generation, candidate release, trust state, latest head and evidence digest.
13. A stale but validly signed snapshot or a restored Product DB head is rejected.
14. Pre-signed/unconsumed command is rejected after restore and creates zero Product, history, command-ledger, nonce-ledger or outcome writes.
15. Zero-write proof reaches the real database execution boundary and compares before/after database evidence.
16. Changed target, marker, release, authority head or trust state invalidates prior evidence.
17. Feature Flag remains OFF; no readiness result or successful protocol state silently enables it.
18. Audit evidence is complete and contains no private seed, secret share, credentials or unnecessary raw command payload.

## 9. PB-05 closure criteria and traceability

PB-05 can be considered design-complete only after independent review confirms:

- the local key-administration boundary and one-way REVOKED projection are precisely specified without introducing unauthorized grants or DML paths;
- event_id/sequence/receipt digest map idempotently to local key and append-only audit evidence;
- missing rows, conflicting audit state and partial local transactions have explicit fail-closed behavior;
- signer private-key use is independently disabled and evidenced, not inferred from database status or secret deletion;
- restore evidence binds exact target, marker, candidate release, authority/trust/head state, per-key projection and Installer/privilege evidence;
- pre-signed/unconsumed rejection has a reproducible zero-write proof at the real execution boundary;
- PB-01/PB-04/PB-07 dependencies remain separate and no bundle is treated as readiness authorization;
- acceptance tests map to each invariant and independent review finds no conflict with DM-108/109/110/113/116 and B5.

**Current disposition:** proposed provider-neutral design draft only. PB-05, Phase B and B9 remain OPEN pending independent review and cross-contract reconciliation. This does not authorize implementation, restore or operations.

## 10. Explicit non-authorization

No code, schema, SQL, migration, role/grant, provider, algorithm, credential, key/secret, infrastructure, Staging/Production access, restore, D4, deployment or Feature Flag action is authorized by this document.

CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0 MUST remain OFF. B9 remains OPEN.
