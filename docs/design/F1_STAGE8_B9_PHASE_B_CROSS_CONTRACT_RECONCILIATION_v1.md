# F1 Stage 8 — B9 Phase B Cross-Contract Reconciliation Review

**Review date:** 2026-12-05  
**Branch:** feature/f1-provisioning-installer  
**Review type:** Architecture-lead internal consistency review of the Phase B draft set.  
**Disposition:** **CONSISTENT DRAFT SET — NOT INDEPENDENTLY APPROVED; PHASE B NOT CLOSED.**  
**B9 status:** OPEN.  
**Feature flag:** CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0 — MUST remain OFF.

## 1. Purpose and review boundary

This review performs one cross-document consistency pass across the consolidated Phase B design, PB-01 through PB-07 supplements and approved DM-108 through DM-116 / B5 / B8 contracts. It is intended to prevent repeated isolated reviews and to identify remaining blockers before an independent design review.

This is an internal architecture-lead review, not the independent security/design review required for Phase B closure. It does not approve implementation, select providers/algorithms, or authorize any operational activity.

## 2. Phase B document set

| Finding | Draft interface document | Scope decomposed | Current disposition |
|---|---|---|---|
| PB-01 | F1_STAGE8_B9_PHASE_B_RECOVERY_GATE_AND_FENCING_INTERFACE_v1.md | Gate state, ingress close, admission set, quiescence/fencing, readiness issue/consume/invalidate | Proposed; direct DB execution boundary remains unresolved |
| PB-02 | F1_STAGE8_B9_PHASE_B_JOURNAL_AND_CHECKPOINT_INTERFACES_v1.md | Immutable append, lookup, head/range verification, checkpoint lifecycle and durable receipts | Proposed; independent reconciliation pending |
| PB-03 | F1_STAGE8_B9_PHASE_B_ROOT_ERA_TRUST_TRANSITION_INTERFACES_v1.md | Bootstrap, Root/ERA fingerprints, quorum/observer, manifests, Root rotation, ERA re-anchor, atomic trust store | Proposed; independent reconciliation pending |
| PB-04 | F1_STAGE8_B9_PHASE_B_REGISTRY_CONTINUITY_AND_RECOVERY_INTERFACES_v1.md | Two-Witness continuity records, backup reconciliation, quarantine/rebuild, Witness loss and generation disablement | Proposed; independent reconciliation pending |
| PB-05 | F1_STAGE8_B9_PHASE_B_LOCAL_REVOCATION_AND_RESTORE_EVIDENCE_INTERFACES_v1.md | Local one-way REVOKED projection, audit mapping, signer disablement, restore bundle and zero-write proof | Proposed; independent reconciliation pending |
| PB-06 | F1_STAGE8_B9_PHASE_B_PRODUCT_COMMAND_AND_SIGNER_INTERFACES_v1.md | command_id, actor/operation scope, replay/authz, concurrency, signer request/custody/revocation | Proposed; independent reconciliation pending |
| PB-07 | F1_STAGE8_B9_PHASE_B_PROTOCOL_COMPLETION_VS_GATE_READINESS_v1.md | Protocol COMPLETE versus restore evidence, one-time readiness, consumption, invalidation and rollout | Proposed; independent reconciliation pending |

The consolidated Phase B design links all seven supplements. The design-review findings register records design work for each PB item and retains every closure checkbox as OPEN.

## 3. Cross-contract invariants checked

### 3.1 Revocation and projection ordering

The draft set preserves the following order without substitution:

1. Close all signed-command ingress paths and establish a new gate/fencing generation.
2. Prove every transaction admitted under the prior generation is terminal or conclusively fenced.
3. Durably append the immutable revocation event to the independent journal.
4. Create and verify the checkpoint for that exact committed journal head.
5. Obtain PREPARED from both independent Witnesses.
6. Commit the exact checkpoint advancement through Registry linearizable CAS and verify the durable Registry receipt.
7. Obtain matching COMMITTED receipts from both Witnesses and verify current trust/head freshness.
8. Apply the one-way local REVOKED projection with matching append-only audit evidence; independently prove signer denial for the revoked key.
9. Submit the complete target-bound evidence to the external Recovery Gate.
10. Keep ingress closed until a separate one-time readiness authorization is issued and consumed at the authoritative execution boundary.

This reconciles DM-108 event-first/fencing with the stronger DM-110/DM-113 requirement that Registry and both Witnesses complete before local projection/final acknowledgement.

### 3.2 Trust and quorum boundaries

- Root custody remains 2-of-3 custodians plus independent observer.
- ERA authorization remains a separate 2-of-3 trustee quorum plus independent observer; Root custodians and ERA trustees do not overlap.
- Initial Root and ERA fingerprints require two separately controlled confirmation channels/records.
- Root, ERA, online authority snapshot-signing and Product command-signing purposes remain distinct.
- No provider, algorithm, threshold technology, named person or infrastructure topology was selected.
- ERA quorum loss or untrusted ERA verification material disables the affected authority generation; there is no self-replacement.

### 3.3 Registry and Witness continuity

- The two Witnesses remain 2-of-2; there is no 1-of-2 or majority fallback.
- Each Witness maintains its own append-only PREPARED and COMMITTED lifecycle records; PREPARED is never mutated into COMMITTED.
- Registry recovery depends on exact matching continuity from both Witnesses and authenticated Registry receipts, not the Registry backup or journal alone.
- Unresolved Registry/Witness outcomes remain unresolved; no timeout-based abort, fabricated receipt, automatic truncation or silent re-genesis is allowed.
- Authority, journal, Registry, Witness-history, gate and restore generations remain distinct.

### 3.4 Product command and signer boundary

- command_id remains a caller-generated UUIDv4, stable across retries and distinct from event_id, advancement_id, operation_id and sign_request_id.
- Same ID/same semantics replays the original outcome; changed semantics and cross-actor/operation reuse fail closed.
- Authorization is re-evaluated before replay results are disclosed.
- Database execution is responsible for single-effect concurrency; process-local locks are insufficient.
- Product signing remains in a dedicated non-human signer boundary. Web Workers and Runtime cannot access private seed material; process environment is not the seed store.
- Product keys cannot be reused for Root, ERA or authority snapshot purposes.
- Revocation must disable both database verification acceptance and signer-side use of the revoked private key.

### 3.5 Protocol completion, readiness and rollout

The draft set distinguishes:

- ADVANCEMENT_COMPLETE;
- LOCAL_REVOCATION_RECONCILED;
- RESTORE_EVIDENCE_VERIFIED;
- READINESS_AUTHORIZED (one-time authorization issued, not yet consumed);
- ADMISSION_AUTHORIZED (authorization consumed at the authoritative execution boundary);
- ROLLOUT_APPROVED (separate Phase J decision).

PB-01 was refined so READY does not itself admit traffic; admission follows one-time consumption. The Feature Flag remains an independent control and is not changed by any protocol or readiness result.

## 4. Static source-level review of the current execution and P3 lock boundaries

Read-only inspection of the current branch establishes the following facts:

- The Stage 5 contract identifies `catalog_security.consume_signed_command(bytea,bytea)` as the single Runtime entry point. It is `SECURITY DEFINER`, owned by `pinmarket_verifier`, and the Installer manifest grants `EXECUTE` to `pinmarket_runtime` on that function. The Runtime does not receive direct ledger-table or ledger-API access.
- The current function performs lock-free signature/key verification, then L1 command+nonce advisory locks, L2 key-row `FOR SHARE` and re-verification, L3 Category `FOR UPDATE`, L4 User `FOR SHARE`, L5 candidate Assignment `FOR UPDATE` in ascending primary-key order, and L6 ledger/Product/history/outcome writes in one caller transaction.
- The P3 `revoke_catalog_role` path locks the target Scope first, then authority candidates plus target Assignment in one ascending-primary-key statement, re-selects authority from the locked rows and performs the one-way revoke. The existing `RevokeCatalogRoleLockOrderTests` uses two Django transaction threads to prove the old assignment-order deadlock is avoided.
- That P3 test does not invoke `consume_signed_command`, does not race with an external Gate close, and does not prove direct database-function admission is fenced. The current `consume_signed_command` SQL body and manifest contain no B9 Gate/readiness/fencing check.

**Architecture consequence:** the direct Runtime call path is now identified precisely, but Gate enforcement is not implemented or specified at that SQL execution boundary. Any later gate design must define how a current external gate generation is checked/consumed for every invocation, how all in-flight invocations are enumerated/fenced, and where the admission resource sits relative to L1–L6 and P3's Scope/Assignment locks. A stale Product-DB projection or application-only boolean cannot satisfy this. No mechanism/provider is selected here.

## 5. Remaining blocking design dependencies

The following items remain unresolved and must not be hidden by the completed draft documents:

1. **Gate-boundary and DB identity review:** independently validate the PB-01 two-layer candidate: no Runtime database bypass, fail-closed external ingress, authenticated generation-bound GateAdmissionLease supplied through a database-verifiable interface (not a mutable GUC), local projection anti-rollback/reconciliation and exact transaction drain proof. Explicitly resolve the current `pinmarket_runtime` EXECUTE grant and the versioned function interface needed to authenticate a GateAdmissionLease. PB-01 recommends, but does not approve, a Gate-only DB identity with EXECUTE on the versioned entry point while the application Runtime identity cannot invoke it; this amends the Stage 5 privilege contract and requires separate authorization. The current two-argument SQL function does not yet implement the Gate check.
2. **P3 concurrency/lock-order reconciliation:** validate the proposed L0 admission barrier before Stage 5 L1–L6, ensure no code path acquires L0 after domain locks, and prove no cycle with P3 Scope/Assignment ordering. A real PostgreSQL test must race direct `consume_signed_command`, Gate close and `revoke_catalog_role`.
3. **Gate trust/bootstrap:** define and independently pin the GateAdmissionLease authenticator without reusing Product, Root, ERA or Authority Snapshot-Signing key purposes; reconcile this trust reference with PB-03.
4. **Independent review:** a reviewer independent of this drafting pass must reconcile PB-01…PB-07 against DM-108…DM-115, B5/B8 and DM-116, record findings and approve closure or return specific corrections.
5. **Implementation qualification remains later:** even after Phase B design closure, Phase C provider/failure-domain qualification and later implementation/isolated acceptance gates require separate authorization.

The earlier Installer workflow's Django test job stopped at the existing five Commerce models.E034 system-check errors before the P3 `RevokeCatalogRoleLockOrderTests` were reached. This is not evidence that P3 failed. The direct execution-boundary design dependency therefore remains unresolved and untested; do not claim otherwise.

## 6. Test and change scope for this review

- This review and PB-03…PB-07 additions are documentation-only.
- No code, SQL, schema, migration, role/grant, key/secret, provider, infrastructure, restore, D4, deployment or Feature Flag change was made.
- No GitHub Actions workflow was dispatched for these documentation changes.
- The previous workflow run 47522263635 was inspected separately; its three Job outcomes are recorded in the conversation, not represented as new test evidence for this document batch.

## 7. Closure decision

**Phase B remains NOT CLOSED. B9 remains OPEN.**

The current draft set is internally aligned on the shared ordering, trust/quorum separation, Registry/Witness continuity, local projection, Product signer boundary and readiness/rollout separation. It is ready for one independent cross-contract review focused on the four blocking dependencies in Section 4. Do not repeat the same broad review unless a source contract or draft changes materially; resolve specific findings against this review record.

CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0 MUST remain OFF.
