# F1 Stage 8 — B9 Phase B Recovery Gate, Quiescence and Fencing Interface

**Status:** Phase B design supplement — proposed, provider-neutral, not independently approved.  
**Parent:** DM-108, DM-110, DM-113, DM-114, DM-115 and DM-116.  
**Review finding:** PB-01.  
**Scope:** logical Recovery Gate state, ingress quiescence, in-flight transaction fencing, evidence and readiness authorization interfaces.  
**Not authorized:** implementation, code, SQL/schema/migrations, roles/grants, cryptographic/provider selection, credentials/keys/secrets, infrastructure, Staging/Production access, restore, D4, deployment or Feature Flag changes.  
**Feature flag:** `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0` — MUST remain OFF.

## 1. Governing invariants

This supplement decomposes the existing DM-108/DM-110 requirements; it does not weaken or replace them.

1. The external Recovery Gate is the authority for signed-command ingress readiness. A Product DB boolean or restored DB row is never sufficient.
2. Every path capable of invoking the signed-command database function is within the same logical gate boundary. This includes direct database-function callers, background workers, web/API ingress and any privileged execution path.
3. Gate closure has a linearization point. After that point, no new signed-command transaction may be admitted under the old open generation.
4. Every admitted transaction is bound to the exact gate/fencing generation under which it began. A stale worker or transaction cannot become valid merely because the gate later reopens.
5. The gate may progress from QUIESCING only after every transaction admitted under the previous open generation is proven terminal or conclusively fenced. A timeout or missing worker response alone is not proof.
6. Journal append, checkpoint verification, Registry/Witness advancement, local REVOKED projection and restore evidence remain separate ordered operations. Gate closure does not itself revoke a key or prove authority completion.
7. A successful Registry/Witness protocol result is not readiness authorization. Gate readiness is separately evaluated and bound to the exact deployment/restore target.
8. Any unknown gate state, stale fencing generation, evidence mismatch, loss of independent trust/head freshness or inability to prove quiescence fails closed.
9. No operator may manually clear a pending operation, decrement a generation, or reopen ingress by changing Product DB state.

## 2. Gate identity and versioned records

Every gate-owned request, receipt and readiness authorization binds at least:

- `protocol_version`;
- immutable `gate_id`;
- `authority_id` and `authority_generation`;
- monotonic `gate_generation` (fencing generation);
- `operation_id` (stable caller-generated idempotency identity);
- `operation_kind` (for example REVOCATION, RESTORE_RECONCILIATION, READINESS_INVALIDATION);
- exact target identity where applicable;
- exact candidate release identity where applicable;
- trust epoch and manifest sequence where applicable;
- latest independently verified journal/checkpoint/Registry head where applicable;
- canonical request/evidence digest;
- issuer identity and authenticated authorization context reference.

A generation is never reused, decremented or inferred from a restored Product DB. Timestamps are audit metadata and do not establish ordering or freshness. Unsupported versions, missing fields, duplicate identities, non-canonical content or mismatched authority/generation fail closed.

## 3. State model

The externally authoritative state is one of:

| State | Meaning | Signed-command ingress |
|---|---|---|
| `CLOSED` | Default or deliberately closed; no readiness authorization is active | Denied |
| `QUIESCING` | New admission is denied; transactions from the prior open generation are being drained/fenced | Denied |
| `RECONCILING` | Quiescence is proven; independent revocation/restore evidence is being reconciled | Denied |
| `READY` | A fresh, exact-target, one-time readiness authorization has been issued and not invalidated | Denied |
| `ACTIVATION_PENDING` | Authorization is reserved for one activation_id; DB projection preparation is pending/in progress | Denied |
| `LEASE_ISSUED` | External Gate consumed the authorization and issued a generation-bound lease; DB activation is not yet proven | Denied |
| `ADMISSION_AUTHORIZED` | DB execution boundary verified/activated the lease and returned a durable receipt; external ingress remains denied pending receipt verification | Denied at external ingress |
| `INGRESS_ENABLED` | External Gate verified the DB activation receipt and enabled only the exact target/release/generation | Allowed only for that exact target/release/generation |
| `BLOCKED` | Evidence, trust, freshness, fencing, activation or policy invariant failed or is uncertain | Denied |

The externally authoritative state and monotonic generation are maintained outside the Product DB restore domain. A local DB projection may mirror state but cannot change or independently establish it.

### 3.1 Allowed transitions

- `CLOSED → QUIESCING`: authenticated close request; gate advances the fencing generation and establishes the close linearization point.
- `QUIESCING → RECONCILING`: only after the gate has independently verified terminal/fenced status for every transaction admitted under the immediately preceding open generation.
- `RECONCILING → READY`: only after the exact operation's required independent evidence, current trust/head checks and target-bound policy checks pass; the Gate issues an unused one-time authorization.
- `READY → ACTIVATION_PENDING`: reserve the exact authorization for one immutable activation_id; no lease or ingress is active.
- `ACTIVATION_PENDING → LEASE_ISSUED`: after the non-admitting DB projection-preparation receipt is verified, the external Gate consumes the authorization and issues the exact generation-bound lease.
- `LEASE_ISSUED → ADMISSION_AUTHORIZED`: after the DB boundary verifies/activates the lease and returns a durable activation receipt; external ingress is still denied.
- `ADMISSION_AUTHORIZED → INGRESS_ENABLED`: only after the external Gate verifies the DB activation receipt and enables the exact ingress target.
- `READY/ACTIVATION_PENDING/LEASE_ISSUED/ADMISSION_AUTHORIZED/INGRESS_ENABLED → CLOSED`: explicit close, new revocation, restore, target/release/head/trust change, readiness invalidation or administrative safety action; any old lease is invalid under the new generation.
- Any state `→ BLOCKED`: contradiction, unknown outcome, missing proof, stale generation, trust failure, evidence mismatch or inability to establish current state.
- `BLOCKED → CLOSED`: only through an authenticated, audited recovery transition that preserves prior evidence and establishes a new gate generation. It does not itself reopen ingress.

No transition may skip quiescence for a revocation operation. No timeout-driven transition to RECONCILING or READY is permitted. A BLOCKED state cannot be cleared by deleting or overwriting the evidence that caused it.

## 4. Logical interface operations

Transport, authentication technology and endpoint names remain unselected. The following operations define required semantics only.

### 4.1 `close_ingress`

**Caller:** authorized revocation operator or recovery coordinator, according to operation policy.  
**Input:** stable operation_id, operation kind, authority identity/generation, reason classification, target identity if applicable, request digest.  
**Effect:** atomically deny new admission, transition to QUIESCING, advance gate_generation and bind the operation to that generation.  
**Result:** durable gate receipt containing gate_id, operation_id, previous/current generation, close linearization reference, state and authenticated issuer.

Exact retry with the same operation_id and digest returns the original receipt. Same ID with changed semantics is a permanent conflict. A response timeout is an unknown outcome; caller must query by the same ID.

### 4.2 `get_gate_operation`

**Caller:** authorized coordinator/verifier.  
**Input:** gate_id, authority_id/generation, operation_id.  
**Result:** authenticated current state, gate_generation, immutable request digest, close receipt, outstanding transaction summary and durable evidence references.

Unauthenticated absence, stale cache, timeout or unavailable gate is not proof that closure did not occur. Conflicting results require quarantine.

### 4.3 `get_quiescence_status`

**Caller:** authorized coordinator/verifier.  
**Input:** gate_id, operation_id, closed gate_generation and prior open generation.  
**Result:** independently verifiable set/commitment of all transactions admitted under the prior open generation and terminal/fenced disposition for each, including a completeness proof that no admission was omitted.

A caller-provided count or a list assembled solely from application logs is insufficient. The admission/execution boundary must be the authoritative source for transaction lifecycle evidence.

### 4.4 `complete_quiescence`

**Caller:** gate-controlled coordinator after independent verification.  
**Preconditions:** gate is QUIESCING; close receipt is valid; the prior generation is fenced against new work; every previously admitted transaction is proven terminal or conclusively fenced; no unresolved transaction outcome remains.  
**Effect:** durably records the quiescence evidence digest and transitions to RECONCILING.  
**Result:** immutable quiescence receipt binding operation_id, closed generation, prior generation, transaction-set commitment and evidence digest.

No timeout, worker silence or operator assertion may satisfy the preconditions. If one transaction's outcome is unknown, remain QUIESCING or transition to BLOCKED; do not append the revocation event as an effective completed operation.

### 4.5 `submit_reconciliation_evidence`

**Caller:** authorized reconciliation coordinator.  
**Input:** exact operation_id, authority/generation, target/restore identity where applicable, journal event receipt, checkpoint, Registry receipt, both Witness PREPARED and COMMITTED receipt sets when DM-113 applies, current trust/head verification, local projection evidence and signer key-disablement evidence where required, and canonical evidence digest.  
**Effect:** stores an immutable evidence submission/reference; it does not itself open ingress or mutate independent source evidence.  
**Result:** accepted/rejected/pending disposition with exact missing or conflicting evidence classes.

Evidence is operation- and target-bound. Re-submission of identical evidence is idempotent. Changed evidence for an immutable completed operation is a conflict; a new reconciliation attempt must use a new operation identity while preserving the prior history.

### 4.6 `authorize_readiness`

**Caller:** separately authorized recovery/deployment coordinator; never Product Runtime or Product signer.  
**Input:** exact target identity, restore generation and marker (for restore), candidate release, authority identity/generation, gate_generation, trust epoch, manifest sequence, latest verified journal/checkpoint/Registry head, exact Registry receipt and both Witness COMMITTED receipt references/digests, local projection and signer key-disablement evidence where applicable, restore_evidence_id/bundle digest where applicable, evidence digest and policy version.  
**Effect:** evaluates every applicable independent gate and, only on success, transitions to READY and issues a one-time authorization bound to the exact input tuple.  
**Result:** authenticated readiness authorization ID, exact binding tuple, current gate_generation, single-use semantics and verification evidence digest.

The authorization is not a reusable boolean. It cannot be copied to another target, release, restore marker, authority generation, head or gate generation.

### 4.7 Readiness activation across Gate and Product DB

PB-07 defines the detailed receipt-driven sequence. The logical operations are:

1. Reserve the one-time readiness authorization for one immutable activation_id; state becomes ACTIVATION_PENDING and ingress remains denied.
2. Under exclusive L0, the Gate-control DB principal prepares a non-admitting local projection for the exact target/generation and returns a durable receipt.
3. The external Gate consumes the reserved authorization and issues a GateAdmissionLease bound to that receipt, activation_id, target and generation; state becomes LEASE_ISSUED, still not ingress-open.
4. The Gate-control DB principal verifies/activates the exact lease under exclusive L0 and returns a durable DB activation receipt.
5. The external Gate verifies that receipt and records ADMISSION_AUTHORIZED while external ingress remains denied.
6. The external ingress controller enables only the exact target/release/generation and records INGRESS_ENABLED.

These are separate durable operations across trust/DB domains, not one distributed atomic transaction. Every step has a stable identity, authenticated lookup and idempotent retry. Any unknown outcome, mismatch, restore, invalidation or trust uncertainty leaves admission denied. The local projection is never the authority for current external Gate state. A stale lease or restored projection must not be sufficient to execute a command; PB-01 AR-01/AR-02 remain blocking until the live-target and anti-rollback proof is complete.

### 4.8 `invalidate_readiness`

**Caller:** gate itself on observed safety event, or authorized operator/coordinator.  
**Triggers:** new revocation, new restore, target/release change, authority/head/trust change, gate uncertainty, fencing anomaly, evidence expiry/revocation or policy-defined safety event.  
**Effect:** invalidates any unused/reserved authorization and any lease issued under the prior generation, advances gate_generation, and closes external ingress. If DB projection preparation or lease activation has occurred, Gate-control must acquire exclusive L0, mark the exact projection CLOSED/non-admitting and return a durable projection-closure receipt. If that cannot be proven, the Gate remains BLOCKED and ingress denied.  
**Result:** durable invalidation receipt binding old authorization, activation_id, any lease_id, cause, prior/new generation and affected target, plus the DB closure receipt where applicable.

No old authorization or lease can be reactivated. A fresh complete reconciliation, new activation_id and authorization under a fresh generation are required.

## 5. In-flight transaction and fencing contract

Each transaction admitted to the signed-command execution boundary MUST be associated with:

- unique transaction/admission identity;
- exact authority_id and authority_generation;
- gate_id and gate_generation;
- admission receipt/reference;
- command_id and nonce identity where applicable;
- lifecycle state: ADMITTED, EXECUTING, COMMITTED, REJECTED, ABORTED or FENCED;
- terminal commit/abort/fence evidence reference.

The gate close operation has one linearization point. Admission and close must be serialized by a control boundary so a transaction is either:

1. admitted under the prior generation before the close point and therefore included in the quiescence set; or
2. rejected after the close point.

There must be no ambiguous third state.

Every execution/commit boundary checks that the transaction's fencing generation is still valid for the operation it is attempting. Once a newer closed generation is established, a stale worker cannot begin or commit a signed command using an earlier generation. A transaction that already crossed an irreversible commit boundary before closure is recorded as COMMITTED and included in the complete transaction set; a transaction that did not commit must be proven ABORTED or FENCED before quiescence completes.

The implementation must define how a transaction holding database locks is drained or fenced without allowing a stale worker to resume. A process heartbeat, worker shutdown request, HTTP request count or elapsed timeout is not sufficient proof. The admission/fencing resource must have an explicit global lock-order position relative to the existing signed-command L1–L6 order and the P3 Scope/Assignment order; it must not introduce a cycle or permit any caller to bypass the gate. The selected mechanism must be tested with two or more real database connections and concurrent close/commit races, including a direct call to the sole Runtime-executable function `catalog_security.consume_signed_command(bytea,bytea)` and a concurrent `revoke_catalog_role` operation. No particular lock, lease, token-signature scheme or provider is selected by this design.

## 5.1 Candidate two-layer admission fence for the direct database entry point

**Candidate for independent review; not yet approved or selected for implementation.** Static inspection identifies `catalog_security.consume_signed_command(bytea,bytea)` as the sole Runtime-executable signed-command entry point. The following provider-neutral pattern is proposed to cover direct SQL callers without relying on Django/HTTP checks and without moving the existing Stage 5 row-lock order.

### A. External ingress control

- All access capable of invoking the signed-command function must pass through one Gate-controlled database ingress/admission path. Database network policy must deny a bypass route from Web Workers or other application clients directly to that execution capability.
- The current Stage 5 contract grants EXECUTE on the function to `pinmarket_runtime`. That grant cannot remain usable by an application identity that can bypass the Gate. Before implementation, the owner must explicitly choose and authorize either (a) all connections using that credential are exclusively mediated by the Gate controller and the credential is unavailable to application workers, or (b) EXECUTE is moved to a Gate-only database identity while the application Runtime identity cannot invoke the function directly. Option (b) amends the Stage 5 privilege contract and requires a separate role/grant authorization. **Architecture recommendation for review:** prefer (b), a Gate-only identity with EXECUTE on the versioned signed-command entry point and no such EXECUTE on the application Runtime identity; this gives a clean bypass boundary while preserving ordinary Runtime DB access. This recommendation is not an approval. Neither option is selected or authorized here.
- The in-function GateAdmissionLease check is defense-in-depth; it does not replace the no-bypass connection/identity boundary. The current SQL entry point accepts only envelope and signature; a Gate lease must be supplied through a versioned, authenticated function/request interface or an equally unforgeable channel. A caller-settable PostgreSQL GUC, HTTP header not verified by the database, or application-only boolean is not acceptable. Any function-signature/EXECUTE-grant change requires an explicit Stage 5 contract amendment and separate authorization.
- The ingress controller is fail-closed: loss of Gate control, loss of current authorization, proxy failure or target uncertainty denies new signed-command calls.
- The controller binds connections/transactions to the exact target, release and current gate_generation. Old-generation sessions are terminated or fenced before a later generation is admitted.
- Other application database traffic may use its separately approved path; this Gate boundary must specifically and completely mediate every invocation of the signed-command function.

### B. Database execution-boundary check

The signed-command function retains the existing lock-free phase-1 envelope/signature verification. After that phase and before any command/nonce or domain-row locking, it must acquire the L0 admission barrier and validate a generation-bound GateAdmissionLease (or equivalent authenticated capability) against a Gate-owned local projection. The capability binds gate_id, gate_generation, authority_id/generation, exact target identity, candidate release, trust/head state, readiness authorization identity and the PRODUCT_CREATE admission purpose.

The local projection contains the current Gate state/generation and the minimum trust/binding data required for the function to reject stale or wrong-target capabilities. It is a projection only: the external Gate remains authoritative. Runtime cannot write this projection or administer its trust material. The function rejects absent, malformed, wrong-purpose, wrong-target, stale-generation, invalidated or unauthenticated capabilities before any business/ledger write.

### C. Lock-order placement

The proposed logical order is:

- **Phase 1 prelude — existing lock-free envelope/signature/key verification** remains unchanged and occurs before lock acquisition.
- **L0 — Gate admission barrier:** acquire a transaction-scoped shared admission barrier and validate the current Gate projection/lease;
- **L1 — existing command + nonce advisory locks** in the already approved numeric order;
- **L2 — existing key row FOR SHARE and signature/key re-verification;
- **L3 — Category FOR UPDATE;
- **L4 — User FOR SHARE;
- **L5 — candidate Assignment rows FOR UPDATE in ascending primary-key order;
- **L6 — existing ledger, Product, history and outcome writes.

L0 must be acquired before L1 and held until the signed-command transaction reaches COMMIT/ROLLBACK. It must not be acquired after any L1–L6 lock. If implemented as an advisory barrier, it requires a reserved lock namespace that cannot collide with the existing command/nonce advisory-lock keys. The existing L1-before-row-lock rule remains intact because L0 is an admission barrier, not a domain-row lock. The precise primitive is not selected here.

### D. Close and quiescence sequence

1. External Gate denies new signed-command admission and blocks all direct/bypass Runtime database routes.
2. Gate obtains the exclusive side of L0. This waits for every in-flight signed-command transaction holding shared L0 to finish; new invocations cannot pass the barrier.
3. While holding exclusive L0, Gate advances gate_generation and writes CLOSED to the local projection, binding the new generation and exact target.
4. Gate records the exclusive-barrier receipt and verifies no prior-generation function transaction remains active. It then releases the barrier.
5. Any invocation that reaches the database after release must observe CLOSED or a mismatched old lease and reject before L1/business writes. External ingress remains denied.

This supplies a database-execution linearization point as well as the external ingress close. A worker that passed HTTP routing but has not passed L0 is not admitted; it will see the closed/new generation and fail. A transaction that already holds shared L0 is included in the drain and must complete before exclusive L0 is obtained.

### E. Reopening after readiness

1. Complete the required journal/checkpoint/Registry/Witness, local projection, signer-disablement and target-bound restore evidence.
2. Reserve the one-time readiness authorization for an immutable activation_id; do not yet issue a usable lease.
3. Under exclusive L0, prepare the exact target/release/gate_generation projection in a non-admitting state and obtain the durable DB receipt.
4. The external Gate consumes the reserved authorization and issues a GateAdmissionLease bound to the DB receipt and activation_id.
5. Under exclusive L0, verify and activate the exact lease/projection; obtain a durable DB activation receipt.
6. The external Gate verifies the DB activation receipt and records ADMISSION_AUTHORIZED while external ingress remains denied.
7. The external ingress controller enables only the exact target/release/generation and records INGRESS_ENABLED.

This sequence follows PB-07 and is receipt-driven; it is not a distributed atomic transaction. Unknown/partial outcomes remain closed. A restored Product DB row cannot reopen ingress. The live target identity and current Gate trust/generation must be proven from outside the Product DB restore domain; a local projection plus a previously valid lease is insufficient. If the external Gate/controller or target attestation is unavailable, admission remains denied.

### F. P3 compatibility and proof obligation

The existing Stage 5 L1–L6 order is preserved after L0. The P3 `revoke_catalog_role` path continues to lock Scope first and then all authority/target Assignment rows in ascending primary-key order; it must never acquire L0 after those locks. The Gate close path takes L0 and updates only Gate-owned projection state; it does not lock Category, User, Scope, Assignment, key or ledger rows.

Before implementation acceptance, a real PostgreSQL concurrency test must race:
- direct invocation of the versioned signed-command function using the proposed Gate-only DB identity (or the exclusively Gate-mediated identity if option (a) is later approved);
- Gate close/exclusive L0 acquisition;
- concurrent `revoke_catalog_role` under the P3 Scope/Assignment order;
- a stale-generation lease after the Gate has reopened under a newer generation.

The test must also prove the application `pinmarket_runtime` identity cannot bypass the Gate-only function boundary if option (b) is approved. It must prove no deadlock, no stale-generation admission, no command omitted from quiescence, and no partial Product/history/ledger/nonce/outcome writes.

### G. Open trust and qualification items

The GateAdmissionLease authenticator and its trust bootstrap must be independently verifiable and must not reuse Product command, Root, ERA or Authority Snapshot-Signing private keys. Its exact trust relationship with PB-03, canonical format, cryptographic suite, controller/proxy technology, DB projection schema and control identity remain Phase B review / later Phase C qualification items. No code, schema, role/grant, key, provider or infrastructure change is authorized.

## 5.2 Adversarial review dependencies — PB-01 remains open

The candidate in §5.1 has undergone an architecture-lead adversarial review recorded in `F1_STAGE8_B9_PHASE_B_PB01_ADMISSION_FENCE_ADVERSARIAL_REVIEW_v1.md`. This is not independent approval. The candidate is **not yet acceptable for Phase B closure** until the following are resolved:

1. **Restore-safe target identity:** prove that the execution boundary is bound to the exact live database target using identity/attestation that is not copied or rolled back with Product DB backups. A target ID stored only in the restored database is insufficient.
2. **Cross-domain activation:** external readiness consumption, local DB projection installation, lease issuance, local lease activation and external ingress enablement span independent transactions. Define an idempotent receipt-driven state machine; do not imply a distributed atomic commit.
3. **Gate lease trust:** define the dedicated Gate lease-signing purpose, independently pinned verification key, custody, rotation/revocation and anti-rollback. It must remain separate from Product, Root, ERA and Authority Snapshot-Signing purposes.
4. **Lease scope and replay:** define whether the lease is reusable within one generation, session/connection/command scoped, how each invocation receives a unique admission identity, and how expiry, replay, concurrent use and in-flight invalidation behave.
5. **DB control privileges:** define separate least-privilege execution and Gate-control/projection capabilities, their protected database functions, ownership, credentials and network boundaries. Runtime/application workers must hold neither Gate capability.
6. **L0 close proof:** define external ingress denial before exclusive L0 acquisition, exact transaction drain, lock namespace separation, connection-pool/failover/cancellation behavior, and prove no cycle with Stage 5 L1–L6 or P3 Scope/Assignment ordering.

A restored local OPEN projection, old generation or old lease must never be sufficient to execute a signed command. If current target identity, Gate trust or current generation cannot be independently established at the execution boundary, the only valid result is rejection and a closed Gate.

## 5.3 Recommended logical separation of Gate principals

**Architecture recommendation for the next review; not an approved role/grant change:**

1. **Product Runtime principal:** retains ordinary application database permissions but has no EXECUTE privilege on the signed-command function and no access to Gate control/projection procedures.
2. **Gate ingress execution principal:** the only application-facing database principal allowed to execute the versioned signed-command function. It has no direct table DML, key administration or Gate projection write privileges. Its credential is available only to the Gate ingress controller, never Django/Web Workers or general application processes.
3. **Gate control principal:** can invoke only narrowly scoped Gate close/prepare/activate procedures that acquire the exclusive L0 barrier and update the Gate-owned projection. It cannot execute signed Product commands or administer keys/ledger/Product rows directly.
4. **Gate lease-signing authority:** holds the separate GateAdmissionLease signing capability and issues leases only under the external Gate state machine. Its private signing material is unavailable to both DB principals and Product Runtime.
5. **Database verifier/owner boundary:** validates the signed lease and exact binding using public trust material; it does not hold the Gate lease private key. Gate projection objects are writable only through the Gate-control procedures.

The ingress controller must not be able to mint or renew leases by itself; the lease signer must not be able to write Product data; the Gate-control principal must not be able to execute Product commands. Network policy must deny application clients a direct route to the Gate execution capability. This separation is preferred over sharing `pinmarket_runtime` credentials with a proxy because a shared credential leaves a bypass path indistinguishable from legitimate Runtime use.

This recommendation requires a versioned Stage 5 function/interface amendment, Installer manifest transition, Django adapter routing change and separately authorized role/grant changes before implementation. None is authorized by this design note.

## 6. Ordering with revocation and Registry/Witness advancement

The binding sequence is:

1. Authenticate and authorize the revocation request; fix immutable operation_id and target key identity.
2. Close ingress and advance the gate fencing generation.
3. Prove every prior-generation transaction terminal or fenced; obtain durable quiescence receipt.
4. Append the immutable KEY_REVOKED event to the independent journal; obtain durable acknowledgement.
5. Create and verify the checkpoint for the exact journal head.
6. Obtain PREPARED from both independent Witnesses.
7. Commit the exact advancement by Registry linearizable CAS and verify its durable receipt.
8. Obtain COMMITTED from both Witnesses and verify all five DM-113 evidence facts plus current trust/head freshness.
9. Apply the one-way local REVOKED projection through the existing key-administration boundary; verify matching local audit evidence and independently verify signer denial for the revoked key.
10. Submit complete evidence to the external gate. Ingress remains closed until separate target-bound readiness policy authorizes reopening.

This ordering honors DM-108's event-first requirement after quiescence and the stronger DM-110/DM-113 requirement that independent Registry/Witness evidence precedes local projection and final completion. A failure at any step after closure leaves ingress closed and the operation pending or blocked. Retry uses the same immutable event/advancement identity for the same logical write.

## 7. Error classes and required behavior

| Error | Meaning | Required behavior |
|---|---|---|
| GATE_UNAVAILABLE | Current gate state cannot be independently read | Deny ingress; no inferred open state |
| CLOSE_OUTCOME_UNKNOWN | Close may have committed but response is missing | Query same operation_id; remain fail-closed |
| STALE_GATE_GENERATION | Caller/transaction presents old generation | Reject and audit; never auto-upgrade token |
| QUIESCENCE_INCOMPLETE | At least one prior-generation transaction unresolved | Remain QUIESCING/BLOCKED; do not append revocation as complete |
| ADMISSION_SET_INCOMPLETE | Cannot prove all prior admissions are represented | BLOCKED; preserve evidence |
| FENCE_PROOF_INVALID | Fencing evidence missing, stale or contradictory | BLOCKED; preserve evidence |
| READINESS_BINDING_MISMATCH | Target/release/marker/head/trust/generation differs | Reject authorization/consumption |
| READINESS_REPLAY | One-time authorization already consumed or invalidated | Reject and audit |
| EVIDENCE_INCOMPLETE | Required journal/checkpoint/Registry/Witness/projection evidence missing | Remain RECONCILING |
| EVIDENCE_CONFLICT | Independent evidence disagrees | BLOCKED; quarantine |
| COMPLETE | All protocol evidence verified | Does not alone authorize ingress |

## 8. Minimum acceptance tests for PB-01

All tests run only in a disposable isolated environment with synthetic identities, throw-away keys and no production data.

1. Gate defaults CLOSED after fresh bootstrap, restart and loss of local Product DB state.
2. Every known ingress path, including direct database-function execution, is denied while CLOSED/QUIESCING/RECONCILING/BLOCKED.
3. Concurrent admission and close race: each transaction is either admitted before the close linearization point and appears in the quiescence set, or rejected after it; no omission.
4. Two real database connections: close races with a transaction holding the relevant execution locks; quiescence does not complete until commit/abort/fence is proven.
5. A stale worker attempts execution after a newer fencing generation; reject with no Product/history/ledger/nonce/outcome writes.
6. A worker disappears while transaction outcome is unknown; no timeout-based quiescence completion.
7. Lost close response followed by same-operation lookup returns the original gate generation/receipt.
8. Same operation_id with changed request digest is rejected.
9. Partial quiescence evidence or incomplete admission-set proof keeps gate closed.
10. Journal append is not attempted before quiescence proof.
11. Journal append succeeds but checkpoint/Registry/Witness step fails; gate remains closed and exact operation is reconciled idempotently.
12. Local REVOKED projection is not applied before both Witness COMMITTED receipts and current-head verification.
13. New revocation, restore marker, target, candidate release, authority head or trust epoch invalidates prior readiness.
14. One-time readiness authorization cannot be replayed or consumed for a different target/generation.
15. Protocol COMPLETE without separate readiness authorization never opens ingress.
16. Gate restart, failover, loss of one control-plane dependency and unavailable independent trust state all fail closed.
17. Audit proves every state transition, close generation, transaction disposition and readiness consumption without exposing secrets or sensitive payloads.
18. Direct invocation of the versioned signed-command function using the Gate ingress execution principal races with Gate closure and a concurrent P3 `revoke_catalog_role`; every command is either admitted before the close linearization point and included in the quiescence proof, or rejected after it, with no deadlock, stale admission or partial writes.
19. The application `pinmarket_runtime` principal cannot EXECUTE the signed-command function or any Gate-control procedure; the Gate-control principal cannot execute signed Product commands; the lease signer cannot write Product data.
20. A correctly signed stale lease, restored local OPEN projection, restored old trust pin, old target identity and old Gate generation are each rejected. Tests must include restore into both the same logical target and a replacement target.
21. Every readiness activation boundary is fault-injected before/after durable commit; partial states remain non-admitting and retries reconcile by the original IDs.
22. Lease replay, concurrent reuse, wrong command/target/purpose, expired or revoked lease, and lease rotation/revocation races are rejected or handled exactly as the reviewed lease-scope contract specifies.

## 9. Phase B exit evidence for PB-01

PB-01 may be considered design-complete only when:

- the authoritative admission/execution boundary is explicitly identified and shown to cover every direct database-function path;
- the close linearization point and admission serialization contract are unambiguous;
- the transaction lifecycle source and complete admission-set proof are defined;
- stale-worker fencing and commit/abort terminal evidence are specified;
- the one-time readiness binding, receipt-driven activation and invalidation semantics are reconciled with DM-108 and DM-116;
- restore-safe live-target identity and current Gate trust/generation are independently verifiable outside the Product DB restore domain;
- Gate execution, Gate control and Gate lease-signing principals have separate least-privilege contracts and no application Runtime bypass;
- the acceptance tests map to the actual P3 concurrency/lock-order implementation boundary, including the direct Runtime function and concurrent role revocation, without assuming a particular technology;
- independent review confirms no contradiction with DM-108, DM-110, DM-113 and DM-115.

This supplement does not close PB-01 until that review is recorded.

## 10. Explicit non-authorization

This is a documentation-only logical interface proposal. It does not authorize implementation, provider/algorithm selection, credentials, keys/secrets, infrastructure, code, schema, SQL, migrations, roles/grants, Staging/Production access, restore, D4, deployment or Feature Flag changes.

B9 remains OPEN. `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0` MUST remain OFF.
