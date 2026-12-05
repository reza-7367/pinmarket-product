# F1 Stage 8 — B9 PB-01 Admission Fence Adversarial Review

**Review date:** 2026-12-05  
**Branch:** feature/f1-provisioning-installer  
**Review type:** Architecture-lead adversarial review of the PB-01 candidate against Stage 5, PB-03, PB-07, DM-108 and DM-115.  
**Disposition:** **CANDIDATE NOT ACCEPTABLE FOR PHASE B CLOSURE YET.**  
**Independence:** This is an internal review by the architecture lead, not the required independent security review.  
**Authorization:** Documentation-only. No code, SQL, schema, migration, role/grant, key, secret, provider, infrastructure, restore, D4, deployment or Feature Flag action is authorized.  
**Feature flag:** `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0` — MUST remain OFF.

## 1. Scope and inspected source facts

This review evaluates the proposed two-layer PB-01 candidate:

1. Gate-controlled external database ingress with no application Runtime bypass.
2. A generation-bound GateAdmissionLease validated inside the signed-command database function under L0 before the existing Stage 5 L1–L6 lock order.
3. A Gate-only database identity as the recommended, but not approved, replacement for the current Runtime EXECUTE grant.

The current Stage 5 contract still exposes only `catalog_security.consume_signed_command(envelope bytea, signature bytea)` to `pinmarket_runtime`. The function is SECURITY DEFINER and owned by `pinmarket_verifier`. The Django adapter calls this two-argument function. The current SQL function and Installer manifest do not implement B9 Gate enforcement.

Stage 5 lock order remains L1 command/nonce advisory locks → L2 key row FOR SHARE and re-verification → L3 Category FOR UPDATE → L4 User FOR SHARE → L5 Assignment rows FOR UPDATE in ascending ID → L6 ledger/Product/history/outcome writes. P3 role revocation locks Scope first, then authority candidates plus target Assignment rows in ascending ID order. P3 does not currently acquire a Gate admission lock.

## 2. Blocking adversarial findings

### AR-01 — Restored target identity and anti-rollback are not proven

The PB-01 draft binds a lease to an exact target and says a restored Product DB projection is not authoritative. However, it does not define how the database execution function proves that the database it is executing on is the exact externally authorized target.

A target identifier stored only in the Product database can be copied by backup/restore. A restored database may therefore contain an old OPEN projection, old gate_generation and old lease-verification material. If an old but cryptographically valid lease is replayed to that restored database, the local projection alone cannot prove that the external Gate has since closed or advanced the generation.

**Required design resolution:**
- Define an immutable target identity that is not copied or rolled back with the Product DB backup.
- Define how the database execution boundary obtains/verifies that identity without trusting a caller-supplied target string, mutable GUC, HTTP header or restored row.
- Define how old leases become unusable after close, restore, failover, target replacement or generation advance, including the case where the local projection is restored to an earlier state.
- Specify the independent monotonic/attestation source and its failure behavior. If current external state cannot be proven, execution must fail closed.

A proxy's routing policy is necessary but is not, by itself, proof that the SQL function cannot be reached through another path using a stolen or misrouted credential.

**Indistinguishability constraint:** if the verifier's entire trusted state consists of Product-DB rows restored from a snapshot plus a previously valid signed lease, it has no information that distinguishes the pre-close world from the post-close restored world. Therefore no design based only on a local projection and a previously issued bearer lease can prove current external Gate generation after restore. At least one freshness/identity input must be outside the Product DB restore domain and independently verified at the execution boundary (for example, an authenticated current Gate check, a non-restorable target-bound attestation, or an independently monotonic trust/fencing service). These are candidate classes, not a provider/technology selection. A dedicated proposed logical contract now records the impossibility boundary, required trust inputs, per-invocation freshness protocol, restore/failover behavior and adversarial acceptance evidence: `F1_STAGE8_B9_PHASE_B_PB01_AR01_TARGET_IDENTITY_AND_FRESHNESS_CONTRACT_v1.md`. This narrows the design requirement but does not select or prove a realizable mechanism; AR-01 remains OPEN.

### AR-02 — External Gate consumption and local DB activation are not one atomic transaction

PB-07 describes atomic consumption of a one-time readiness authorization and issuance of a GateAdmissionLease. PB-01 separately describes updating the local DB projection under exclusive L0 and issuing the lease. These operations span an external Gate authority and a Product PostgreSQL transaction; they cannot be assumed to commit atomically.

**Required design resolution:** define an explicit idempotent cross-domain activation protocol with durable states and receipts, for example:
1. External Gate reserves the exact readiness authorization for one target/generation without yet making ingress usable.
2. DB Gate-control boundary installs the exact target/generation projection under exclusive L0 and returns a durable receipt; projection remains non-admitting.
3. External Gate consumes the reservation and issues the authenticated generation-bound lease only after verifying that receipt.
4. DB boundary verifies and activates the exact lease under exclusive L0 and returns an activation receipt.
5. External ingress admits traffic only after verifying the final activation receipt and current external Gate state.

This is a sequencing shape for review, not a selected provider or implementation. The existing PB-07 supplement now specifies the five receipt-driven operations in detail: reserve readiness consumption; prepare a non-admitting DB projection; consume the authorization and issue the lease externally; activate the lease in DB; and enable external ingress only after verifying the DB activation receipt. It also defines stable activation_id lookup, exact-retry semantics, unknown-outcome reconciliation, invalidation and fail-closed partial states. **AR-02 is therefore addressed at the logical design-draft level by PB-07; it is not independently approved or operationally proven.** Every timeout/unknown outcome must remain queryable by the same immutable operation ID; retries must be idempotent; partial completion must remain closed.

### AR-03 — Gate lease trust bootstrap and lifecycle are underspecified

PB-01 correctly prohibits reuse of Product command, Root, ERA and Authority Snapshot-Signing private keys. PB-03 separates Recovery-Gate trust from those trust purposes, but the current draft set does not yet define the GateAdmissionLease signing identity and its independent verification bootstrap.

**Required design resolution:**
- Define a dedicated Gate lease-signing purpose and immutable key identity, separate from Product, Root, ERA and snapshot keys.
- Define how its public verification material is independently pinned at the database execution boundary, how pin changes/rotation/revocation are authorized, and how the pin resists Product DB restore/rollback.
- Define signer custody and separation from the Gate controller/database credentials. A controller that can mint arbitrary leases must not be the sole authority that decides whether those leases are valid.
- Define canonical token fields, signature verification boundary, key lifecycle, trust epoch, invalidation and fail-closed unknown outcomes. Algorithm/provider choice remains deferred.

### AR-04 — Lease reuse, per-command admission and replay semantics are ambiguous

The readiness authorization is one-time, but the GateAdmissionLease appears to authorize repeated signed-command invocations for one generation. The draft does not explicitly define whether the lease is reusable, session-scoped, connection-scoped or command-scoped.

**Required design resolution:** define the lease as a generation-scoped capability or another explicit scope; state whether it can authorize multiple commands; bind each invocation to its own unique admission/transaction identity and command_id; define replay handling, concurrent use, expiry/renewal, revocation and the treatment of in-flight commands when a lease is invalidated. Do not confuse one-time readiness consumption with per-command authorization.

### AR-05 — Gate control-plane database privileges and projection ownership are incomplete

The candidate recommends a Gate-only identity for executing the versioned signed-command function, but does not fully define the separate authority that writes/activates the local Gate projection or acquires the exclusive L0 close/reopen barrier.

**Required design resolution:**
- Define distinct least-privilege database capabilities for signed-command execution and Gate-control/projection operations.
- Runtime/application workers must have neither capability.
- Gate projection writes must occur only through narrowly scoped database functions or equivalent protected procedures; no broad table DML grant.
- Define object ownership, function ownership, EXECUTE grants, connection-pool/session behavior, credential custody, network allow-list and the exact Stage 5 amendment/Installer manifest transition.
- The Gate-control path must not gain key-registry, ledger, Product or general verifier administration privileges merely to update its projection.

**Recommended logical split:** Product Runtime has no signed-command EXECUTE; a Gate ingress execution principal alone may execute the versioned command function; a separate Gate-control principal may call only close/prepare/activate procedures; a separate Gate lease-signing authority holds the private signing capability; the DB verifier checks public trust material. The ingress controller cannot mint leases, the signer cannot write Product data, and Gate control cannot execute Product commands. This is a recommended architecture boundary, not a selected role naming scheme or approved grant. No role name or grant is approved by this review.

### AR-06 — L0 close semantics need a complete lock and failure contract

The proposed L0 shared transaction lock held through COMMIT/ROLLBACK is directionally compatible with Stage 5 because it is acquired before L1 and does not change the existing domain-row order. However, the design must still prove:
- external ingress is denied before the exclusive L0 close lock is requested, so new work cannot continuously queue ahead of closure;
- exclusive close waits for every previously admitted shared-L0 transaction to commit/abort, and unknown outcomes remain closed;
- Gate-control projection writes happen while holding exclusive L0 and do not acquire Category, User, Scope, Assignment, key or ledger locks;
- P3 never acquires L0 after Scope/Assignment locks;
- lock namespace and key allocation cannot collide with L1 command/nonce advisory locks;
- connection pooling, transaction pooling, cancellation, backend loss, prepared transactions and failover cannot release or bypass the barrier while a command can still commit.

A real PostgreSQL test must race direct signed-command execution, Gate close, P3 `revoke_catalog_role`, stale-lease replay and a restore/old-target scenario. It must prove no deadlock, no stale admission, complete drain, no partial writes and no bypass by the application Runtime identity.

## 3. Required cross-document updates

- PB-01 must incorporate AR-01 through AR-06 and keep the current two-layer design explicitly marked as a candidate.
- PB-07 must distinguish readiness reservation, external consumption, lease issuance, local DB activation and final external ingress enablement.
- PB-03 must define the Gate lease trust purpose/bootstrap and prove separation from Root, ERA and snapshot signing.
- The consolidated Phase B design and PB findings register must link this review and retain PB-01 as OPEN.
- The cross-contract reconciliation record must replace the earlier generic Gate-boundary statement with these concrete blockers.

## 4. Review decision

The two-layer direction remains a reasonable candidate, but it is **not yet a complete or proven execution fence**. In particular, target anti-rollback and cross-domain activation are correctness/security blockers, not implementation details that may be deferred to Phase C.

PB-01 remains OPEN. PB-03 and PB-07 also remain OPEN pending the linked trust-bootstrap and readiness/activation refinements. No Phase B closure is recommended until these contracts are reconciled and independently reviewed.

## 5. Test and change scope

This review is documentation-only and uses static source inspection. No workflow was dispatched and no tests were run. The latest inspected workflow run is 47522263635: Synthetic Installer and Real Django-migrated Schema jobs passed; the Django job stopped at `manage.py check` due five existing Commerce `models.E034` index-name errors, before the P3 and signed Product-create tests ran. This does not establish a P3 failure.

`CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0` MUST remain OFF.
