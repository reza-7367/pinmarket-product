# F1 Stage 8 — B9 Phase B Cross-Contract Reconciliation Review

**Review date:** 2026-12-05  
**Branch:** feature/f1-provisioning-installer  
**Review type:** Architecture-lead internal consistency review of the Phase B draft set.  
**Disposition:** **DRAFT SET HAS BLOCKING PB-01/PB-03/PB-07 GAPS — NOT INDEPENDENTLY APPROVED; PHASE B NOT CLOSED.**  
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

The consolidated Phase B design links all seven supplements. The design-review findings register records design work for each PB item and retains every closure checkbox as OPEN. The PB-01 candidate received a further adversarial review in `F1_STAGE8_B9_PHASE_B_PB01_ADMISSION_FENCE_ADVERSARIAL_REVIEW_v1.md`; it identified six blocking gaps involving restore-safe target identity, cross-domain activation, Gate lease trust, lease scope/replay, DB control privileges and L0 failure/lock behavior.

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
- READINESS_AUTHORIZED (one-time authorization issued, not yet reserved);
- ACTIVATION_PENDING (authorization reserved; DB projection preparation pending);
- LEASE_ISSUED (authorization consumed externally and generation-bound lease issued; DB activation pending);
- ADMISSION_AUTHORIZED (DB lease/projection activation proven; external ingress still denied);
- INGRESS_ENABLED (external Gate verified DB activation receipt and enabled only the exact target);
- ROLLOUT_APPROVED (separate Phase J decision).

PB-01/PB-07 were refined so READY, ACTIVATION_PENDING, LEASE_ISSUED and ADMISSION_AUTHORIZED do not themselves enable external ingress; INGRESS_ENABLED follows verified DB activation receipt and external Gate enablement. The Feature Flag remains an independent control and is not changed by any protocol or readiness result.

## 4. Static source-level review of the current execution and P3 lock boundaries

Read-only inspection of the current branch establishes the following facts:

- The Stage 5 contract identifies `catalog_security.consume_signed_command(bytea,bytea)` as the single Runtime entry point. It is `SECURITY DEFINER`, owned by `pinmarket_verifier`, and the Installer manifest grants `EXECUTE` to `pinmarket_runtime` on that function. The Runtime does not receive direct ledger-table or ledger-API access.
- The current function performs lock-free signature/key verification, then L1 command+nonce advisory locks, L2 key-row `FOR SHARE` and re-verification, L3 Category `FOR UPDATE`, L4 User `FOR SHARE`, L5 candidate Assignment `FOR UPDATE` in ascending primary-key order, and L6 ledger/Product/history/outcome writes in one caller transaction.
- The P3 `revoke_catalog_role` path locks the target Scope first, then authority candidates plus target Assignment in one ascending-primary-key statement, re-selects authority from the locked rows and performs the one-way revoke. The existing `RevokeCatalogRoleLockOrderTests` uses two Django transaction threads to prove the old assignment-order deadlock is avoided.
- That P3 test does not invoke `consume_signed_command`, does not race with an external Gate close, and does not prove direct database-function admission is fenced. The current `consume_signed_command` SQL body and manifest contain no B9 Gate/readiness/fencing check.

**Architecture consequence:** the direct Runtime call path is now identified precisely, and PB-01 proposes an L0/lease candidate, but Gate enforcement is not implemented. The adversarial review establishes that the candidate is not yet a complete fence: the database still lacks a defined proof of exact live target identity after restore, the Gate lease trust pin lacks an independently defined anti-rollback bootstrap, and external Gate consumption cannot be treated as atomic with local PostgreSQL projection activation. PB-07 now sketches a receipt-driven multi-step activation sequence, but it remains a candidate requiring independent validation. No mechanism/provider is selected here.

## 5. Remaining blocking design dependencies

The following items remain unresolved and must not be hidden by the completed draft documents:

1. **Restore-safe target identity and anti-rollback (AR-01 refinement recorded; proof still OPEN):** `F1_STAGE8_B9_PHASE_B_PB01_AR01_TARGET_IDENTITY_AND_FRESHNESS_CONTRACT_v1.md` formalizes the indistinguishability boundary and requires an independently authenticated target-incarnation proof plus fresh current-Gate admission context for each invocation, bound to command_id and semantic digest. A target ID or Gate projection stored only in the restored DB is insufficient; a stale signed lease must fail on an old/restored target. No concrete attestation/freshness mechanism is selected or proven, so AR-01 remains a closure blocker.
2. **Cross-domain readiness activation (logical sequence specified; independent acceptance OPEN):** PB-07 now specifies the five receipt-driven boundaries—external reservation, non-admitting DB projection preparation, external consumption/lease issuance, DB lease activation and external ingress enablement after DB receipt verification. It defines stable activation_id lookup, exact retries, unknown-outcome reconciliation and fail-closed partial completion; no distributed atomic commit is assumed. AR-02 is addressed in the current design draft, but remains subject to independent review and later isolated crash/fault-injection proof.
3. **Gate lease trust/bootstrap:** define a dedicated GateAdmissionLease signing purpose, independently pinned public verification material, separate custody/controller boundary, rotation/revocation and restore-safe monotonic trust state. It must not reuse Product, Root, ERA or Authority Snapshot-Signing keys.
4. **Lease scope and DB control privileges:** define reusable generation-scoped versus per-command/session semantics, replay/expiry/concurrency and unique admission identities; define separate least-privilege Gate execution and Gate-control DB capabilities plus a separate Gate lease-signing authority. The recommended split is: Product Runtime has no command-function EXECUTE; Gate ingress execution alone may execute the versioned command function; Gate control may invoke only close/prepare/activate procedures; lease signer holds no Product DB privilege. Resolve the current `pinmarket_runtime` EXECUTE grant and versioned function interface. This remains an architecture recommendation, not an approved Stage 5 amendment; any privilege/interface change requires separate authorization.
5. **P3 concurrency/lock-order reconciliation:** validate L0 before Stage 5 L1–L6, ensure no code path acquires L0 after domain locks, and prove no cycle with P3 Scope/Assignment ordering. A real PostgreSQL test must race direct signed-command execution, Gate close, `revoke_catalog_role`, stale-lease replay and restore/old-target access.
6. **L0 failure contract:** define ingress denial before exclusive close, complete transaction drain, lock namespace, connection/transaction pooling, cancellation, backend loss, prepared transactions and failover semantics.
7. **Independent review:** a reviewer independent of this drafting pass must reconcile PB-01…PB-07 against DM-108…DM-115, B5/B8 and DM-116, record findings and approve closure or return specific corrections.
8. **Implementation qualification remains later:** even after Phase B design closure, Phase C provider/failure-domain qualification and later implementation/isolated acceptance gates require separate authorization.

The final outcome of workflow run 47522263635 is now confirmed: Synthetic Installer job PASSED; Installer against the REAL Django-migrated schema PASSED (Phases 1–4); Django tests job FAILED at `python manage.py check` because five existing Commerce models.E034 index names exceed Django's 30-character limit. The command invoking `RevokeCatalogRoleLockOrderTests` and signed Product-create tests was printed in the shell step but was never reached because `manage.py check` exited first. Therefore P3 tests were not executed in this run; this is not evidence that P3 failed. No Commerce index or workflow change is authorized here.

## 6. Test and change scope for this review

- This review and PB-03…PB-07 additions are documentation-only.
- No code, SQL, schema, migration, role/grant, key/secret, provider, infrastructure, restore, D4, deployment or Feature Flag change was made.
- No GitHub Actions workflow was dispatched for these documentation changes.
- Workflow run 47522263635 was inspected: Synthetic Installer and Real Django-migrated Schema jobs passed; the Django job stopped before tests at five existing Commerce models.E034 errors. No workflow was dispatched for this document batch.

## 7. Closure decision

**Phase B remains NOT CLOSED. B9 remains OPEN.**

The draft set preserves the approved shared ordering, trust/quorum separation, Registry/Witness continuity, local projection, Product signer boundary and readiness/rollout separation, but PB-01's admission candidate is not yet complete. The six AR-01…AR-06 findings in the adversarial review, plus the PB-03 Gate lease trust and PB-07 activation dependencies, must be resolved before an independent cross-contract review can close Phase B. Do not repeat the broad review; resolve each named blocker against this record.

CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0 MUST remain OFF.
