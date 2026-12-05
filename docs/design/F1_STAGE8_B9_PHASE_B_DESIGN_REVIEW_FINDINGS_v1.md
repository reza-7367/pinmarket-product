# F1 Stage 8 — B9 Phase B Design Review Findings

**Review date:** 2026-12-05  
**Branch:** `feature/f1-provisioning-installer`  
**Review target:** `F1_STAGE8_B9_PHASE_B_IMPLEMENTATION_LEVEL_DESIGN.md` against DM-108 through DM-115 and the DM-116 execution/acceptance package.  
**Disposition:** Phase B is **NOT CLOSED**. The current document is a useful consolidated baseline for the Registry/Witness advancement protocol, but it is not yet a complete implementation-level interface design for the whole B9 boundary.

## 1. Review conclusion

The advancement protocol in the current Phase B design is directionally consistent with the approved architecture:

- The 2-of-2 Witness rule is preserved: both PREPARED receipts precede Registry CAS, and both COMMITTED receipts follow it.
- The immutable `advancement_id` and canonical request digest are kept distinct from Product `command_id` and journal `event_id`.
- Unknown write outcomes remain unresolved; retries reuse the same operation identity; no timeout-based abort or 1-of-2 success is permitted.
- Journal/checkpoint/Registry/Witness completion precedes the local one-way REVOKED projection.
- Root/ERA, provider, cryptographic-suite, infrastructure and rollout choices remain gated; the Feature Flag must remain OFF.

No approved architecture decision needs to be reopened. The findings below are missing or underspecified Phase B contracts, not permission to choose providers or implement them. An internal consistency pass across all seven proposed supplements is recorded in `F1_STAGE8_B9_PHASE_B_CROSS_CONTRACT_RECONCILIATION_v1.md`; it is not independent approval and does not close any finding.

## 2. Blocking Phase B design findings

### PB-01 — Recovery Gate and ingress fencing interface is incomplete

**Source contracts:** DM-108 §§5, 7–9; DM-110 §§4–6; DM-114 §§4–5.

The Phase B design names the Recovery Gate and says revocation starts by quiescing ingress, draining/fencing in-flight transactions, and later reopening only under controlled policy. It does not yet define the logical request/response and durable evidence contract for:

- closing every signed-command ingress path, including direct database-function invocation paths;
- issuing a monotonic gate/fencing generation or token;
- proving that in-flight work has drained or that stale workers/transactions are conclusively fenced;
- binding a quiescence acknowledgement to the exact authority generation and revocation operation;
- keeping the gate closed after uncertain outcomes and safely reopening only under a fresh, target-bound, non-replayable readiness authorization.

**Required Phase B closure:** specify gate states, authorized principals, logical operations, fencing-token lifecycle, drain/fence evidence, stale-token rejection, and the exact evidence required for reopen. A Django-only boolean/check is explicitly insufficient.

**Design work started:** `F1_STAGE8_B9_PHASE_B_RECOVERY_GATE_AND_FENCING_INTERFACE_v1.md` identifies the sole Runtime entry point as `catalog_security.consume_signed_command(bytea,bytea)` and proposes a two-layer Gate candidate: Gate-controlled external DB ingress plus a generation-bound GateAdmissionLease checked under L0 before Stage 5 L1–L6. The architecture-lead adversarial review `F1_STAGE8_B9_PHASE_B_PB01_ADMISSION_FENCE_ADVERSARIAL_REVIEW_v1.md` records six blockers: restore-safe live-target identity/anti-rollback; non-atomic external Gate/PostgreSQL activation; Gate lease trust bootstrap; lease scope/replay; separate least-privilege DB execution/control identities; and L0 close/failover/lock-order proof. The Gate-only DB identity remains a recommendation, not an approval, and any Stage 5 function/privilege amendment requires separate authorization. The focused AR-01 supplement `F1_STAGE8_B9_PHASE_B_PB01_AR01_TARGET_IDENTITY_AND_FRESHNESS_CONTRACT_v1.md` now states why a restored local projection plus old signed lease is indistinguishable from the pre-close state, and requires independently authenticated target identity plus per-invocation Gate freshness at the execution boundary. It deliberately selects no mechanism; AR-01 and PB-01 remain OPEN.

### PB-02 — Journal append and checkpoint lifecycle APIs are incomplete

**Source contracts:** DM-108 §§3–6; DM-110 §§2–5.

The current document defines event/checkpoint fields and the later Registry/Witness advancement, but does not fully define the logical operations and durable lookup contracts for the journal and snapshot signer:

- append an event using caller-stable `event_id`, with authority-assigned sequence and predecessor;
- query/reconcile an event by `event_id` after a lost response;
- prove durable append and authenticated read-after-write;
- obtain the exact committed journal head and construct a checkpoint for that head;
- sign/verify a checkpoint under the accepted manifest and key-purpose policy;
- query checkpoint publication state and reject conflicting content for an existing identity.

**Required Phase B closure:** define the logical operation inputs/results, idempotency rules, error classes, durable receipt envelope and transaction boundary for append, head read, checkpoint creation/signing and verification. Do not select a serialization library, algorithm or provider here.

**Design work started:** `F1_STAGE8_B9_PHASE_B_JOURNAL_AND_CHECKPOINT_INTERFACES_v1.md` proposes append/lookup/head/range-verification and checkpoint prepare/sign/verify interfaces, durable receipt semantics, retry/error behavior and Registry/Witness handoff. It remains a draft pending independent reconciliation against DM-108…DM-110 and DM-113; it does not close PB-02.

### PB-03 — Trust-manifest and Root/ERA transition records are not decomposed

**Source contracts:** DM-109 §§4–8; DM-114 §§2–7.

The Phase B design correctly preserves Root and ERA separation but does not provide implementation-level field/operation contracts for:

- initial bootstrap evidence and the two independently confirmed Root/ERA fingerprints;
- the Root-signed manifest envelope and exact predecessor/epoch/sequence binding;
- the ERA-authorized emergency re-anchor record, including old/new root identities, authority generation, trust transition, incident reference and predecessor state;
- the atomic trust-store transition (old complete state or new complete state, never partial);
- quorum/observer evidence and the enforced no-personnel-overlap rule between Root custodians and ERA trustees;
- permanent ERA loss and the resulting disabled-generation behavior.

**Required Phase B closure:** define logical ceremony records, verification inputs/outputs, state transitions and fail-closed results, while leaving threshold technology, algorithms, physical custody and named people as later qualification gates.

**Design work started:** `F1_STAGE8_B9_PHASE_B_ROOT_ERA_TRUST_TRANSITION_INTERFACES_v1.md` decomposes bootstrap, Root/ERA fingerprints, quorum/observer, manifest, Root rotation, ERA re-anchor and atomic trust-store transitions. It now explicitly identifies a separate GateAdmissionLease signing-purpose/trust record, distinct from Product, Root, ERA and snapshot keys. Its independent bootstrap, pin anti-rollback, key lifecycle and restore-safe current-generation verification remain unresolved dependencies with PB-01 AR-01/AR-03; PB-03 is NOT closed.

### PB-04 — Registry continuity and disaster-recovery contract is too thin

**Source contracts:** DM-111 and DM-112 (as consolidated in DM-116); DM-113 §§6, 10.4–10.5; DM-115 §§4–6.

The current Phase B design forbids self-bootstrap and states that old backups cannot override independent evidence, but it does not fully define the evidence and reconciliation contract for:

- independently retained Registry continuity receipts/checkpoints;
- validating a Registry backup against newer external continuity evidence;
- quarantining and rebuilding a Registry without trusting the Registry/journal/backup under examination;
- distinguishing temporary Witness unavailability from permanent loss or rollback;
- exact-history restoration requirements and the disabled-generation outcome when continuity cannot be proven;
- a separately approved new-generation/re-genesis path, including invalidation of prior-generation keys and commands.

**Required Phase B closure:** specify the evidence objects, authenticated lookup/absence proofs, recovery decision table, quarantine state and generation-disable conditions. No automatic re-genesis or fabricated continuity is allowed.

**Design work started:** `F1_STAGE8_B9_PHASE_B_REGISTRY_CONTINUITY_AND_RECOVERY_INTERFACES_v1.md` now decomposes two-Witness continuity records and heads, authenticated lookup/absence/range proofs, Registry backup reconciliation, quarantine/rebuild, exact-history verification, temporary versus permanent Witness loss, and disabled-generation/re-genesis boundaries. It remains a provider-neutral draft pending independent reconciliation against DM-110/111/112/113/115; PB-04 is NOT closed.

### PB-05 — Local key projection and restore-readiness evidence contract is incomplete

**Source contracts:** DM-108 §§2, 5–10; DM-110 §§4–5; DM-116 §§5, 7 and AT-01/AT-15.

The current design places local projection after the complete Registry/Witness protocol, which is the correct strengthened ordering. It does not yet define:

- the exact key-administration boundary and authorized principal that applies the one-way local `REVOKED` projection;
- the idempotent mapping from external `event_id`/sequence/receipt digest to local key and audit evidence;
- how partial local projection is reconciled without reopening ingress;
- the restore evidence bundle and exact binding among target identity, restore generation/marker, candidate release, authority head, trust state and evidence digest;
- the required zero-write proof for rejected pre-signed/unconsumed commands.

**Required Phase B closure:** define logical projection and restore-evidence operations, idempotency, authorization and proof requirements. The local Product DB remains a projection, never the independent revocation source of truth.

**Design work started:** `F1_STAGE8_B9_PHASE_B_LOCAL_REVOCATION_AND_RESTORE_EVIDENCE_INTERFACES_v1.md` now decomposes the event-to-local-audit mapping, atomic one-way REVOKED projection, signer-side key disablement evidence, partial-failure handling, exact-target restore evidence bundle and zero-write proof for rejected pre-signed/unconsumed commands. It remains a provider-neutral draft pending independent reconciliation against DM-108/109/110/113 and B5; PB-05 is NOT closed.

### PB-06 — Product command-path and B5 signer-custody interface is not yet specified

**Source contracts:** DM-116 Phase E and AT-12–AT-14; approved B5 command/signer baseline.

The design distinguishes `command_id` from `event_id` and `advancement_id`, but the required interface contract for the Product command path is not yet present:

- caller-generated UUIDv4 `command_id` and stable semantics across retries;
- same-ID/same-semantics replay and same-ID/different-semantics rejection;
- actor/operation scoping and authorization re-evaluation on replay;
- concurrency single-effect guarantees and durable retry state;
- dedicated Product signer identity, private-key retrieval boundary and prohibition on private seed access from Django Web Workers/environment variables;
- separation between Product command keys and Root/ERA/authority snapshot keys.

**Required Phase B closure:** specify the command-path and signer-custody interfaces and their acceptance mapping. This is design only; it does not authorize key generation, custody setup or runtime integration.

**Design work started:** `F1_STAGE8_B9_PHASE_B_PRODUCT_COMMAND_AND_SIGNER_INTERFACES_v1.md` now decomposes caller-owned command_id, actor/operation scope, semantic digest, replay and authorization re-check, concurrent single-effect behavior, signer request/response, dedicated identity/private-key boundary, purpose separation and revocation-time signer disablement. It remains a provider-neutral draft pending independent reconciliation against B5/B8 and DM-108/109/116; PB-06 is NOT closed.

### PB-07 — Gate readiness must remain distinct from protocol COMPLETE

**Source contracts:** DM-108 §§7–9; DM-109 §6; DM-114 §5; DM-116 Gate I/J.

The current design correctly states that protocol `COMPLETE` is derived evidence, not a fabricated receipt, and that the Gate may proceed only subject to other controls. Make the separation explicit in the logical API/state model:

- `COMPLETE` means the exact journal/checkpoint/Registry/Witness advancement evidence is verified.
- It does **not** mean restore readiness, deployment readiness, signed-ingress authorization or Feature Flag approval.
- The Gate must issue a separate, one-time authorization bound to exact target, restore generation/marker, candidate release, authority generation, trust epoch/manifest sequence, latest head and evidence digest.
- Any changed binding, new revocation, restore, trust uncertainty or gate uncertainty invalidates readiness and returns to closed/blocked state.

**Required Phase B closure:** add explicit readiness authorization fields, transitions, replay protection and invalidation rules. No API or test may treat protocol completion as permission to open traffic.

**Design work started:** `F1_STAGE8_B9_PHASE_B_PROTOCOL_COMPLETION_VS_GATE_READINESS_v1.md` separates protocol completion, local projection, restore evidence and Phase J rollout. It now models READY → ACTIVATION_PENDING → LEASE_ISSUED → ADMISSION_AUTHORIZED and specifies a receipt-driven candidate sequence: reserve authorization, prepare a non-admitting DB projection, consume authorization/issue lease externally, activate the lease in DB, then enable external ingress only after verifying the DB activation receipt. These steps are not one distributed atomic transaction; unknown/partial outcomes remain closed. Restore-safe target identity and Gate lease trust remain PB-01/PB-03 blockers; PB-07 is NOT closed.

## 3. Cross-contract ordering rule to preserve

For implementation-level clarity, the following precedence must be stated once and used consistently:

1. Quiesce all signed-command ingress and drain or conclusively fence in-flight transactions.
2. Durably append the immutable revocation event to the independent journal.
3. Create and verify the checkpoint for that exact journal head.
4. Obtain both Witness PREPARED receipts.
5. Commit the exact checkpoint advancement through Registry linearizable CAS and verify the durable Registry receipt.
6. Obtain both matching Witness COMMITTED receipts and independently verify all five evidence facts plus current trust/head freshness.
7. Apply the one-way local REVOKED projection and verify matching local audit evidence.
8. Keep ingress closed until the separate Recovery Gate readiness policy authorizes reopening under a fresh generation.

This preserves DM-108's event-first/fencing invariant and the stricter DM-110/DM-113 requirement that the independent Registry and both Witnesses complete before local projection or final revocation acknowledgement.

## 4. Phase B closure checklist

Phase B remains open until all of the following are completed in the design documents and reviewed against the approved contracts:

- [ ] PB-01 Recovery Gate, quiescence and fencing API/state/evidence contract.
- [ ] PB-02 Journal append, head lookup, checkpoint signing and durable receipt contract.
- [ ] PB-03 Root/ERA bootstrap, manifest, quorum and emergency re-anchor record/state contract.
- [ ] PB-04 Registry continuity, backup reconciliation, Witness loss and generation-disable contract.
- [ ] PB-05 Local key projection, audit reconciliation and restore evidence contract.
- [ ] PB-06 Product command-path, command idempotency and B5 signer-custody interface contract.
- [ ] PB-07 Separate Recovery Gate readiness authorization and invalidation contract.
- [ ] Cross-contract ordering above is reconciled in all Phase B-facing documents.
- [ ] Independent review confirms no weakening or contradiction against DM-108…DM-115.

## 5. Explicit non-authorization

This review is documentation-only. It does not authorize Phase C or D, provider selection, cryptographic-suite selection, infrastructure, credentials, key/secret generation, ceremonies, code, schema, SQL, migrations, role/grant changes, Staging/Production access, restore, D4, deployment or Feature Flag changes.

`CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0` MUST remain OFF. B9 remains OPEN.
