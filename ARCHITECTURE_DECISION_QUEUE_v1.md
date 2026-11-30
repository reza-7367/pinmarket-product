# PinMarket — Architecture Decision Queue v1

**Status:** Owner-delegated decision set approved for architecture baseline on 2026-11-18; implementation remains gated  
**Branch:** `architecture/reconciliation-v3.2`  
**Purpose:** Record settled decisions, owner-delegated defaults, and remaining implementation gates.

## 1. Decisions already settled — do not reopen

| Topic | Settled rule |
|---|---|
| Customer payment | One payment for the parent Order across multiple Stores |
| Order structure | Order → one VendorOrder per Store → OrderItems |
| Inventory deduction | At payment, all-or-nothing, atomic; no reservation in v1 |
| Catalog hierarchy | Product → optional ProductModel → ProductVariant |
| Sellable Catalog identity | ProductVariant only; exactly one SaleUnit |
| Catalog/Commerce boundary | StoreProduct, StoreOffer, CommercialPackage, Inventory are Commerce-owned |
| Shared stock | Inventory belongs to StoreProduct; all offers for it share stock |
| Catalog governance | Four roles: CATALOG_ADMIN, CATALOG_EDITOR, CATALOG_REVIEWER, CATALOG_VIEWER; permission-based |
| Attribute scope/types | PRODUCT/MODEL/VARIANT; seven approved data types |
| GTIN | Exact VariantPackage revision; no auto-merge/reassignment |
| Orders | Immutable snapshots and history protection |
| Post-dispatch stock | No restock until goods are physically received and inspected as sellable |
| Store membership | OWNER/MANAGER/STAFF with existing ownership/permission rules |
| Original environment | Original project and database remain untouched; PM isolated environment only |

## 2. Decisions approved under owner delegation

The options and recommendations in the original DQ entries below are retained as decision history only. The explicit Approved statements and Section 6 are normative and supersede those earlier recommendations.

### DQ-01 — Vendor verification and Vendor lifecycle (OPEN-011)

**Observed:** `Vendor.is_active` defaults false and is not read by the inspected marketplace paths. All 3 Vendor rows in `pm_dev` are false while all 7 Stores are active. DM-037 already defines Store admin approval through `Store.is_active`.

Options:
- A. Store approval is sufficient for marketplace publication; Vendor is only an ownership/accounting identity. Remove the unused Vendor active flag after migration.
- B. Vendor has a separate platform verification/suspension lifecycle; Store publication additionally requires Vendor ACTIVE.
- C. Vendor verification is required only for finance/payout eligibility, while Store approval governs customer discovery and checkout.

**Recommendation:** C is the least disruptive separation: Store approval controls listing eligibility; Vendor verification controls payout eligibility. If fraud/compliance policy requires suspension to block sales, add a distinct explicit Vendor suspension state and enforce it consistently. Do not infer legacy Vendor status from the current default-false Boolean.

**Approved:** Separate account lifecycle from payout verification; see Section 6.

### DQ-02 — Store lifecycle (OPEN-012)

Current states:
- `Store.is_active`: admin approval/publication;
- `Store.is_open`: operational switch to accept new orders;
- weekly schedule: time-based opening.

Options:
- A. Keep these three concepts; add only `SUSPENDED` as an administrative emergency block.
- B. Formal lifecycle: DRAFT, PENDING_REVIEW, ACTIVE, SUSPENDED, CLOSED, RETIRED, with operational open/closed remaining separate.
- C. Keep current booleans but add closure reason/time and suspension metadata.

**Recommendation:** B for long-term clarity, while mapping existing `is_active=False` to a reviewed pre-publication state and `is_open` to operational availability. Permanent closure must preserve history and should not mean deletion.

**Approved:** Explicit Store lifecycle with separate operational hours; see Section 6.

### DQ-03 — Commission and revenue model (OPEN-006)

Options are defined in `PAYMENT_REFUND_COMMISSION_SETTLEMENT_DESIGN_v1.md`:
- percentage of product subtotal;
- category-based percentage;
- negotiated Vendor rate;
- fixed fee;
- hybrid.

**Recommendation:** start with a simple percentage of eligible item subtotal, excluding delivery fees, with a versioned per-Vendor override only if commercial contracts require it. Do not pick a rate until the commercial contract is known.

**Approved:** Percentage of eligible merchandise subtotal, excluding delivery and separately itemized tax. Discounts are attributed by funding source. Contract rate required; no fabricated default.

### DQ-04 — Vendor payout timing and refund allocation

**Recommendation:** create payable ledger entries only after successful payment capture; hold payout until a defined fulfillment/return milestone; make refund and chargeback adjustments explicit ledger events. Exact milestone and hold window depend on delivery/return policy.

**Approved:** Confirmed delivery + 7-day hold, weekly settlement, proportional refund/commission reversal, negative balances carried forward.

### DQ-05 — Delivery responsibility (OPEN-007)

Options and phased design are in `DELIVERY_RESPONSIBILITY_AND_FULFILLMENT_DESIGN_v1.md`.

**Recommendation:** Store-managed delivery for initial launch, with platform-recorded shipment events; add pluggable courier providers later. This is only a recommendation.

**Approved:** Store-managed only in v1, no pickup or partial shipments; Store receives delivery pass-through; fault-based failed-delivery responsibility.

### DQ-06 — SaleUnit precision and minimum sale increment

Approved architecture requires Decimal Inventory and exactly one SaleUnit per Variant, but exact precision, minimum increment, and rounding have not been fixed.

Options:
- A. Global precision (e.g. 3 decimal places) for all units.
- B. Precision and increment defined per SaleUnit.
- C. Precision and increment defined per Variant, constrained by its SaleUnit.

**Recommendation:** C, with central unit compatibility and bounded precision; a kilogram-based Variant may permit increments such as 0.1 or 0.25 while piece-based Variant defaults to whole units. Do not hardcode example increments as policy.

**Approved:** Per-Variant increment with Decimal(18,6) storage precision; SaleUnit dimension compatibility enforced.

### DQ-07 — Measurement conversion and currency conventions

Need explicit rules for:
- canonical mass/volume/length/count units and supported conversions;
- precision and rounding of package conversion;
- currency code and whether DB stores Toman or Rial;
- gateway amount conversion and rounding.

**Recommendation:** store money in integer minor units for the chosen canonical currency or Decimal with strict precision; select one canonical DB currency convention (Toman is the current UI/business convention) and convert only at the gateway boundary with explicit tests. Measurement conversion uses Decimal and exact dimension compatibility.

**Approved:** Integer Toman in application/database; provider-specific Rial conversion only at gateway adapter boundary.

### DQ-08 — Payment gateway and capture flow (OPEN-005)

The single parent-order payment is settled. Provider choice and flow remain open.

Options:
- authorize → validate stock → capture (if provider supports robust authorization/capture);
- immediate capture → local finalize → idempotent refund compensation if stock finalization fails.

**Recommendation:** prefer authorize/capture when provider supports it and the authorization window covers the checkout; otherwise immediate capture with durable refund obligation and reconciliation worker.

**Approved:** Provider-neutral adapter; authorize/capture if supported, otherwise idempotent capture/refund compensation. Provider procurement remains a later operational selection.

### DQ-09 — Customer cancellation and unpaid order expiry

Currently only Vendor-side cancellation exists; abandoned unpaid orders do not expire (DM-064).

**Recommendation:** define customer cancellation only before Store processing, with a clear state and no stock effect before payment; define unpaid-order expiry when a real gateway is connected, with timeout and idempotent cleanup. Preserve current behavior until policy is approved.

**Approved:** Customer may request cancellation of a PENDING VendorOrder; parent cancellation only while all child VendorOrders are PENDING. 15-minute unpaid intent expiry; no inventory reservation in v1.

## 3. Technical choices approved for the baseline

The technical choices are recorded in DJANGO_POSTGRES_IMPLEMENTATION_ARCHITECTURE_v1.md: modular monolith app boundaries; BigAutoField/bigint internal keys; separate revision tables; composite FKs or constraint triggers for cross-row integrity; transactional database outbox with retry-safe worker; private media storage for pending assets; PostgreSQL search initially and PostGIS in the spatial-search phase; deterministic, idempotent migration batches. Exact batch size is tuned from measured database performance, not a business decision.

## 4. Implementation clarifications and remaining evidence

1. DM-055 allows cancellation from any non-final VendorOrder state, including shipped; later approved rule says post-dispatch goods must be received and inspected before restock. Correct interpretation: keep the status transition unless superseded, but never restock on shipped cancellation alone. A ReturnCase/receipt/inspection event controls post-dispatch stock.
2. Vendor account lifecycle, payout verification, Store publication and operational opening are separate approved state machines. Store CLOSED means owner-requested business closure (reactivation requires review); RETIRED means platform-archived and never publicly sellable. Do not silently map the legacy Vendor.is_active Boolean.
3. Legacy Product category unit is not necessarily sufficient to prove package semantics. Row-level SaleUnit and package conversion require explicit review.
4. Legacy OrderItem product and Store references are mutable/cascade-linked; snapshot and retention work must precede Catalog cutover.
5. DM-048/050 fixes one parent customer payment and per-Vendor accounting. Commission/payout calculation rules are now approved; contract-specific commission rates remain external commercial data.

## 5. Implementation stop line

Owner-level policy selection is closed under the explicit delegation recorded in Section 6. Continue technical design, security remediation planning, row-level mapping, test-baseline recovery, and restore verification. No code/schema/data change is authorized until the implementation gates are satisfied and a separate implementation step is approved.


## 6. Approved decision record — owner-delegated defaults (2026-11-18)

The project owner explicitly delegated selection and approval of the best defaults. The following decisions are approved as the PinMarket v1 baseline. Where a numeric commercial value depends on a signed Vendor contract or gateway capability, the data model and safe default are approved, but the value remains configurable and must not be fabricated for an existing Vendor.

| ID | Approved baseline | Guardrail |
|---|---|---|
| DQ-01 Vendor lifecycle | Separate platform account status from payout/KYC verification. Account states: PENDING_REVIEW, ACTIVE, SUSPENDED, CLOSED. ACTIVE Store publication remains distinct. Vendor suspension blocks new discovery/checkout across all its Stores; payout verification controls withdrawals, not historical orders. | Existing inactive Boolean values are not mapped automatically. Review per Vendor. |
| DQ-02 Store lifecycle | Adopt DRAFT, PENDING_REVIEW, ACTIVE, SUSPENDED, CLOSED, RETIRED as explicit lifecycle; CLOSED is owner-requested closure with reviewed reactivation, RETIRED is permanent platform archival; operational open/closed and weekly schedule remain separate. | Preserve current Store booleans during expand migration; derive target state only through reviewed mapping. |
| DQ-03 Commission | Percentage of eligible merchandise subtotal, excluding delivery fee and separately itemized tax. Vendor-funded discounts reduce the base; platform-funded discounts do not reduce Vendor gross. Store a versioned rule and pinned calculation snapshot per order. | No universal percentage is activated without a Vendor contract. Contract rate is mandatory before Vendor onboarding/payout; no silent fallback. |
| DQ-04 Payout/refunds | Payable ledger begins only after confirmed capture. Release on confirmed delivery plus a 7-calendar-day return/dispute hold; weekly settlement thereafter. Refunds/chargebacks reverse the affected Vendor allocation and commission proportionally. Negative Vendor balance carries forward and blocks payout; manual write-off requires dual approval. | Delivery proof and jurisdictional contract may require longer hold; never pay on shipped alone. |
| DQ-05 Delivery | v1 is Store-managed delivery only. No platform fleet or third-party courier integration; no customer pickup in v1. Store receives delivery fee as pass-through, excluded from commission. Failed-delivery cost follows fault: Store, customer-unavailable/redelivery, or platform error. No partial shipment in v1. | Record method, fee, distance, address, responsibility and event snapshots. No guaranteed delivery slot without capacity. |
| DQ-06 SaleUnit | Per-Variant precision and minimum increment; inventory/order quantities use Decimal(18,6) in SaleUnit. Each Variant defines permitted increment and min/max; count units default to increment 1 unless fractional count is meaningful. | Never infer legacy unit/increment from Category label alone. |
| DQ-07 Measurement/currency | Store money as integer Toman in application/database with explicit amount denomination TOMAN and currency identity IRR. Convert to Rial only at gateway adapter boundary (1 Toman = 10 Rial) when provider contract requires it. Unit conversion uses Decimal, exact dimension compatibility, revisioned factors; round only at defined transaction boundaries. | Provider amount units must be configured and tested; no float arithmetic. |
| DQ-08 Payment gateway | Provider-neutral adapter. Prefer authorize→validate/capture when supported; otherwise immediate capture with durable idempotent refund obligation and reconciliation worker. One successful parent-Order capture; callbacks server-verified/idempotent. | Provider choice deferred to procurement; no provider assumptions in core models. |
| DQ-09 Customer cancellation/expiry | Customer may request cancellation of an individual VendorOrder while it is PENDING; once that VendorOrder enters PROCESSING, support/Vendor review is required. Parent Order cancellation is available only while all child VendorOrders remain PENDING. Unpaid checkout/payment intent expires after 15 minutes; expiry is idempotent and releases no inventory because v1 has no reservation. | No refund/restock solely from customer request. |

### Approval and scope

These are architecture/product defaults selected under the owner's explicit delegation. They supersede recommendation-only status in earlier drafts. Any later commercial contract, legal requirement, provider limitation, or measured operational need may supersede a decision through a versioned record. No existing Vendor is assumed to have accepted a commission rate, delivery obligation, or payout contract.

Approval of these decisions is not approval to mutate the original project or production database. Implementation starts only in isolated PM after readiness gates, with disposable clone/verified backup.
## 7. Signed PostgreSQL write-boundary proof status (2026-11-21)

The disposable Ed25519 proof now passes on PostgreSQL 18 / pgsodium 3.1.11:

- GitHub Actions run `44930291797`, tested commit `753592c17938c82d94dbf2e496fee2aeaa203068`.
- Canonical exact-byte Ed25519 verification, multi-key lifecycle/time policy, append-only replay ledgers, exact retry/conflict/rollback, duplicate-command and duplicate-nonce races, both consume-vs-revocation lock orderings, and Runtime privilege denial passed.
- The outcome remains synthetic; no real Catalog assignment, Audit, or Outbox row was mutated by this proof.
- The role-grant/revoke payload candidate now has strict Python codecs and independent PostgreSQL parsers; CI run `44931423333` on commit `2a4442fdea08445bdae4589cc65906709fcf3756` passed 17 Python tests and PostgreSQL golden-vector/negative assertions.
- The envelope target-type registry now covers every current CatalogScope identity type with stable codes 1–10.
- No Django integration, migration, production role/grant/credential change, or deployment is authorized.

The next disposable proof gate is specified in `ED25519_DOMAIN_AUTHORIZATION_PROOF_PLAN_v1.md`: PostgreSQL-side re-evaluation of current Catalog actor/target/scope/permission/authority rows, followed by actual fixture role grant/revoke + Audit + Outbox atomicity. The binary payload format remains a proof candidate and must be reconciled with the existing JSON event-consumer contract before application integration.

The implementation stop line in Section 5 remains in force for application/schema/data changes. Proof-only CI work does not imply production acceptance or PR readiness.



## 8. DQ-10 — Runtime row-lock and domain-write privilege model (APPROVED: Option B, 2026-11-22)

The current disposable privilege proof gives Runtime SELECT-only access to protected tables and denies direct DML. This is a valid negative proof, but it is not a deployable application privilege model.

### Evidence

- PostgreSQL requires UPDATE privilege on at least one column of each relation locked by `SELECT ... FOR UPDATE`. The new proof assertion passed: the SELECT-only Runtime principal receives SQLSTATE 42501 on current Catalog/Measurement row-lock targets (CI run `45022525482`).
- Current Django services lock Category/Product-family identities, Scope/Assignment, revisions, ReviewRequest/PublicationGroup, GTIN rows, media rows and MeasurementUnit rows.
- Trigger functions also perform invoker-security writes: Product INSERT appends an INITIAL ProductCategoryAssignment; MeasurementUnitRevision INSERT/UPDATE advances MeasurementUnit counter/current-pointer columns.
- A Python ContextVar around CatalogScope.save() is bypassed by bulk_create/raw SQL. The CatalogRoleAssignment GUC marker is caller-settable and is not authentication.
- The normal Catalog/Measurement regression passed 349 tests on the normal test principal (run `45021099858`); it is not a positive test under the final Runtime principal.

### Options requiring comparison

A. **Column-level UPDATE grants for lock/trigger columns.** Keep table DML narrow and grant only the exact columns needed by row locks and invoker triggers. This is viable only where database guards make direct writes to those columns fail closed; every granted column needs a negative direct-SQL test. A column grant that merely makes `select_for_update()` work is not sufficient.

B. **Typed SECURITY DEFINER lock coordinator and signed write operations.** Use a non-login owner/verifier principal, fixed safe search_path, fixed table-specific lock functions and typed state-transition functions. Row locks acquired inside the function persist until the caller's transaction ends. Avoid a generic caller-controlled table/SQL/signing oracle. This offers the narrowest boundary but requires service integration and positive Runtime regression.

C. **Advisory-lock protocol refactor.** Replace selected row-lock edges with typed transaction-scoped advisory locks and align every trigger/service path. This is a broader application and database change; it must prove collision-resistant key derivation and cannot leave old row-trigger lock edges that recreate cycles.

### Delegated decision DQ-10-B — approved

Select **Option B: typed SECURITY DEFINER lock coordinators and signed write operations** for protected Catalog/Measurement write paths, including Product creation. This is the conservative choice under the documented arbitrary-SQL Runtime threat model: it avoids granting Runtime direct UPDATE merely to make ORM row locks work, and it keeps protected mutations behind fixed, typed database entry points.

Implementation constraints:
- Each lock coordinator is table/operation-specific, accepts only typed identity arguments, uses a fixed safe `search_path`, and is owned by a non-login verifier principal.
- The coordinator acquires the documented row lock inside the caller's existing transaction; it never commits independently. Locks remain held until the outer Django transaction ends.
- The signed mutation routine must re-read and validate all security-relevant state after acquiring locks. The application signer is not a general-purpose signing oracle.
- No generic caller-selected table, SQL, column, lock mode, or arbitrary predicate is permitted.
- Runtime receives only the exact EXECUTE grants required for fixed routines; no broad table UPDATE grant is introduced to support `select_for_update()`.
- Trigger-maintained history/counter writes must be owned and authorized through narrowly scoped verifier-owned routines, not caller-settable GUC markers.
- Option C advisory locks are not mixed into this path unless a separate complete lock-graph proof establishes equivalence.

**Product-create proof progress (2026-11-22):** The disposable PostgreSQL proof now passes the typed `lock_product_create_authority()` coordinator, Category → Actor → first qualifying Assignment lock order, independent authority re-evaluation inside the signed mutation, verifier-owned Product INSERT and INITIAL-history trigger, Runtime direct-DML/sequence denial, typed exact replay, outcome-failure rollback, same-command and nonce races, and concurrent distinct Product creation (CI run #183, `45048765576`). The Django envelope codec, Product-only signer and database adapter are implemented behind a disabled-by-default feature flag. Actual Catalog-schema migration and positive Django service execution under a candidate Runtime login remain open gates.

This approval authorizes disposable proof and additive development-branch implementation only. It does not authorize production role/grant/credential changes, production migrations, deployment, or live-data mutation.

### Acceptance gates

1. Freeze the exact table/column/sequence/function grant matrix from the migrated schema.
2. Run the real Django service paths under the candidate Runtime principal, including `select_for_update()`, Product initial Category assignment, Measurement revision counter/current-pointer triggers, Audit/Outbox and rollback.
3. Prove direct SQL, ORM bulk_create/update/delete, GUC spoofing and unauthorized column updates fail.
4. Re-run independent-connection unique-index, trigger-lock and deferred-FK schedules under PostgreSQL 18.
5. Obtain explicit owner approval before production-role grants, verifier DDL integration, migrations or rollout.

**Status: APPROVED — Option B for the target Runtime privilege/row-lock model.** The current signed-write proof and pgsodium compatibility proof remain disposable CI evidence only; approval of the target model is not evidence that its implementation has passed acceptance gates.


## 9. F1 Stage 8 — owner-approved B5/B8 decisions (2026-11-30)

These decisions apply only to the F1 signed Product-create workstream. They are architecture/contract approvals, not implementation or rollout approvals.

### B5 — Signing-key custody (APPROVED)

- **Signing boundary:** dedicated process/component and non-human identity, isolated from Django Web Workers and Runtime DB identity. It may be a separate process in the same deployment; a network microservice is not required.
- **Secret custody:** Phase 1 platform Secret Manager; protected file/mount or in-memory retrieval; no environment-variable injection. KMS/HSM-backed non-exportable signing is a later hardening evaluation.
- **Ceremony:** two independent operators plus an observer. Actual participants must be named before a real ceremony.
- **Audit:** key_audit_log append-only, restricted, and never automatically deleted. Archival/access policy remains to be documented.
- **Rotation:** no arbitrary fixed cadence. Define validity windows and rotation triggers after command-lifetime design and operational rehearsal. Compromise revocation remains immediate and one-way.

Detailed runbook: docs/runbooks/F1_STAGE6_B5_KEY_CUSTODY_SECURITY_REVIEW.md.

### B8 — Stable command identity (APPROVED CONTRACT)

- First real caller: Django product-management form. Existing caller inventory found no production caller; integration is still pending.
- Caller creates UUIDv4 before the first attempt and persists/reuses it unchanged through every retry.
- Same ID + same semantic request replays; same ID + different request rejects; missing ID rejects with signed-create flag ON.
- Authorization is re-evaluated on replay; concurrent duplicate requests create at most one business effect.
- Future API/mobile callers reuse the same service contract. No HTTP endpoint or header is selected by this decision.
- Durable browser retry-state design and actual-form end-to-end proof remain implementation gates.

Detailed contract: docs/runbooks/F1_STAGE6_B8_COMMAND_ID_CALLER_INVENTORY.md.

### Remaining Stage 8 gates

B6 retention/capacity, B7 monitoring/alerting, B2/B10/B11 Staging environment preflight, B9 restore/revocation rehearsal, and D4 Runtime INSERT revocation remain open. D4 must not run before all preceding evidence and a separate explicit approval. Feature Flag remains OFF. No Staging/Production action is authorized here.


## 10. F1 Stage 8 — B6 retention and capacity baseline (2026-11-30)

### Approved Phase-1 retention baseline

- Command ledger, nonce ledger and command outcomes remain online; no automatic deletion/cleanup. This reaffirms D-F1-7 and protects permanent command_id uniqueness, nonce non-reuse and replay outcome recovery.
- key_audit_log remains append-only and is never automatically deleted, consistent with approved B5-D4 / DM-100.
- No arbitrary TTL or calendar retention duration is introduced. The signed-envelope validity window is not a ledger retention period.
- Archive and partitioning are not authorized in Phase 1. A future design must preserve global uniqueness, replay/conflict semantics, nonce protection, audit integrity, restore and rollback, and requires separate explicit owner approval.

Detailed policy and evidence checklist: docs/runbooks/F1_STAGE6_B6_RETENTION_AND_CAPACITY_POLICY.md.

### B6 status

**Policy baseline confirmed; measurement and operational capacity closure remain open.** Required evidence: measured real-schema baseline, representative sustained/burst load test, per-table growth forecast, database/WAL/backup capacity confirmation, separate backup/PITR policy and B9 restore evidence. B7 must define alert thresholds, owners and scale-up/stop actions from measured capacity—not invented thresholds.

No cleanup, archive, partition, SQL, migration, role/grant or deployment action is authorized. Feature Flag remains OFF; D4 remains a separate unexecuted gate.


## 11. F1 Stage 8 — B7 monitoring and alerting (PROPOSAL, 2026-11-30)

B7 proposes read-only observability for signed-command outcomes and idempotency/replay/conflict signals; SQLSTATE classification; Runtime privilege/Installer drift; signer health, Secret Manager access and key lifecycle; B6 record growth/capacity; lock contention, backup/restore and clock health.

Guardrails:
- expected exact replay and ordinary user authorization denial are not critical incidents;
- 23505 must be split into command digest conflict and nonce reuse; it is not synonymous with replay;
- no private seed, secret value, signature, envelope, raw payload or bound SQL values in telemetry;
- no high-cardinality request IDs as metric labels;
- no Runtime grants to protected ledger/audit tables for monitoring;
- no automatic key revocation, cleanup, truncation, archive, D4 or Feature Flag changes from alerts;
- capacity pressure is handled through measured scale-up/rollout hold, never deletion of B6 records.

No numeric threshold, SLO, provider, paging owner or log-retention period is selected without measured workload and owner/platform confirmation. See docs/runbooks/F1_STAGE8_B7_MONITORING_AND_ALERTING.md.

**Status: proposal drafted; owner approval, implementation, alert tests and operational evidence remain open.** No Staging/Production action is authorized.


## 12. F1 Stage 8 — B2 / B10 / B11 platform preflight protocol (2026-11-30)

Readiness protocol documented; real Staging evidence remains absent.

- **B2:** provider/DBA must confirm support for pgsodium preload, `pgsodium.enable_event_trigger=off`, package/version and required provider-side key/getkey mechanism, plus PostGIS. Run the read-only server preflight; after separately approved provisioning, verify installed extension versions, Installer v5 and strict privilege census. If preload/configuration is unsupported, stop; no workaround.
- **B10:** run `clock_check.py --samples 7 --max-skew 1.0` from each application host and the dedicated signer host. Require skew <1 s and independent positive NTP/provider synchronization evidence.
- **B11:** capture exact PostgreSQL/pgsodium/PostGIS versions. PG18 is the current CI baseline (pgsodium 3.1.11, PostGIS 3.6.x). If Staging's major differs, run same-major real-schema tests on the candidate commit. PG >=16 alone is only a minimum check.

Detailed protocol: `docs/runbooks/F1_STAGE8_B2_B10_B11_PLATFORM_PREFLIGHT.md`.

**Status: B2/B10/B11 OPEN / NOT PROVEN ON REAL STAGING.** No provider or version is selected. No provisioning, restart, key ceremony, D4 or Feature Flag action is authorized.


## 13. F1 Stage 8 — B9 restore-time key revocation reconciliation (DM-107 finding; architecture resolved by DM-108)

A restore marker older than a key revocation can roll the key registry and key audit log back to the pre-revocation state. Removing the private seed alone is not sufficient proof that already-signed, unconsumed commands will be rejected by a restored ACTIVE public-key row.

DM-107 records the original security finding. The owner subsequently approved the provider-neutral independent revocation authority architecture under DM-108: append-only external revocation journal, signed snapshots and external fail-closed recovery gate. The binding contract is `docs/design/F1_STAGE8_B9_INDEPENDENT_REVOCATION_AUTHORITY_CONTRACT.md`.

B9 is not closed until implementation and isolated restore/concurrency proof demonstrate that post-marker revocations remain effective, including rejection of pre-signed, unconsumed commands. Trust bootstrap and authority-key custody were subsequently approved as an architecture baseline under DM-109; implementation/provider selections remain deferred. See `docs/design/F1_STAGE8_B9_TRUST_BOOTSTRAP_AND_AUTHORITY_KEY_CUSTODY_CONTRACT.md`.

Protocol: `docs/runbooks/F1_STAGE8_B9_RESTORE_REVOCATION_REHEARSAL.md`. No restore, key, SQL, grant, deployment, D4 or Feature Flag action is authorized.


## 14. F1 Stage 8 — B9 independent revocation authority decision (2026-11-30)

**Owner decision: APPROVED — Option A provider-neutral architecture baseline (DM-108).**

The Phase 1 architecture is an independent append-only revocation journal, canonical authority-signed snapshots and an external fail-closed recovery gate. The journal/head must survive product-database rollback. Authority events are committed durably before local REVOKED projection; ingress is quiesced and in-flight signed-command transactions drained/fenced before the event becomes effective. A local transition failure leaves ingress closed until idempotent reconciliation.

Restore must independently discover the latest authority head, verify snapshot signature and freshness, reconcile all post-marker revocations, and prove rejection of pre-signed/unconsumed commands. Readiness authorization is external and bound to the exact target, restore generation/marker, release and authority head. Runtime and Product signer cannot administer or write the authority.

Binding contract: `docs/design/F1_STAGE8_B9_INDEPENDENT_REVOCATION_AUTHORITY_CONTRACT.md`. Option comparison: `docs/design/F1_STAGE8_B9_INDEPENDENT_REVOCATION_AUTHORITY_PROPOSAL.md`.

**Deferred:** provider, API/transport, concrete encoding and crypto algorithms, trust bootstrap/key ceremony, named operators, recovery coordinator/gate enforcement implementation, replication/durability policy and SLOs. These remain design/implementation inputs, not approved selections.

**Status:** architecture approved; implementation not authorized; isolated restore and concurrency rehearsal outstanding; B9 remains OPEN. No provider provisioning, code, SQL, migration, key/role/grant, Staging/Production action, D4 or Feature Flag enablement is authorized.

## 15. F1 Stage 8 — B9 trust bootstrap and authority key custody (DM-109 approved)

The owner approved the provider-neutral three-part trust model: offline root trust anchor, dedicated online authority snapshot-signing key, and externally held monotonic trust epoch/head state. It specifies independent root-fingerprint bootstrap, signed trust manifests, key-purpose binding, anti-rollback checks, controlled rotation, online-key compromise response and a separate root recovery path.

Proposal: `docs/design/F1_STAGE8_B9_TRUST_BOOTSTRAP_AND_AUTHORITY_KEY_CUSTODY_PROPOSAL.md`.

**Status: ARCHITECTURE APPROVED; implementation not authorized.** Provider, algorithms, quorum/recovery-anchor model, trust-store transport, named custodians and implementation remain undecided. No key or secret is to be generated/provisioned from this approval. B9 remains OPEN.


## 16. F1 Stage 8 — B9 journal integrity and freshness assurance (DM-110 approved)

The owner approved a provider-neutral architecture addressing journal tampering, event reordering, suffix truncation, forked histories and stale signed checkpoints. It proposes a contiguous predecessor-linked event chain, signed head checkpoints and an independently retained monotonic checkpoint registry outside the Product DB restore domain and journal-writer administrative domain.

The proposed revocation ordering requires both durable journal append and independent checkpoint receipt before the event is declared effective and local REVOKED projection proceeds. Restore verifies the entire journal through the latest independently discovered registry head. Any mismatch or unavailable registry fails closed.

Design history: `docs/design/F1_STAGE8_B9_JOURNAL_INTEGRITY_AND_FRESHNESS_PROPOSAL.md`. Binding approved contract: `docs/design/F1_STAGE8_B9_JOURNAL_INTEGRITY_AND_FRESHNESS_CONTRACT.md`.

**Status: ARCHITECTURE APPROVED; implementation not authorized.** Hash/signature algorithms, canonical serialization, registry-vs-witness topology, replication/durability model, provider and implementation remain open. No implementation or operational action is authorized. B9 remains OPEN.

## 17. F1 Stage 8 — B9 registry disaster recovery (DM-111 PROPOSAL)

The independent revocation journal and monotonic checkpoint registry now have integrity/freshness controls under DM-108 through DM-110, but recovery of the registry itself remains an unresolved trust boundary. A registry cannot prove its own latest state from its own backup or solely from the journal it attests.

**Proposed invariants (awaiting owner approval):**
- Retain append-only, monotonic registry-continuity receipts outside the registry's own storage, backup, administrative and restore failure domains.
- Independently controlled witnesses/evidence repositories attest each accepted registry advancement. No single administrator or Product component controls all evidence.
- Restore registry backups only as quarantined candidates; reconcile against the independently proven latest receipt/head, then verify the full DM-110 journal chain and all post-marker revocations.
- Witness disagreement/unavailability, missing receipts, conflicting heads or uncertain freshness keep the recovery gate closed and signed-command ingress quiesced.
- No self-bootstrap from the journal or registry backup under investigation. Total continuity-evidence loss requires fail-closed operation; any emergency re-genesis must create a new authority generation and invalidate all prior-generation signing keys/commands, under separate explicit approval.

**Deferred:** witness count/quorum, topology/provider, receipt/ack protocol, emergency re-genesis quorum/anchors, algorithms/serialization, RTO/RPO and named operators.

Proposal: `docs/design/F1_STAGE8_B9_REGISTRY_DISASTER_RECOVERY_PROPOSAL.md`.

**Status: PROPOSAL ONLY — owner approval pending.** No implementation or operational action is authorized. B9 remains OPEN; Feature Flag remains OFF.


## 18. F1 Stage 8 — B9 registry and witness topology assessment (DM-112)

A non-binding technical comparison has been added for three alternatives: protected registry within the Recovery Gate; standalone independent Witness; and hybrid registry/enforcement point plus independently administered continuity evidence.

**Recommendation for detailed design review:** investigate hybrid Option C first; retain standalone Witness Option B as a credible alternative. Embedded Option A requires demonstrably independent administrative, storage, backup and recovery boundaries plus external continuity evidence.

A candidate PREPARED → registry compare-and-set → witness COMMITTED → final acknowledgement protocol addresses partial cross-system commits. It is not assumed atomic and must pass crash/retry/concurrency/recovery tests.

Assessment: `docs/design/F1_STAGE8_B9_REGISTRY_AND_WITNESS_TOPOLOGY_ASSESSMENT.md`.

**Status:** DM-112 Option C and DM-111 are APPROVED; DM-113 further binds the Phase 1 two-Witness 2-of-2 rule. Provider, implementation and operational action remain unauthorized. B9 remains OPEN pending proof.

## 19. F1 Stage 8 — DM-111 approved; DM-112 Option C selected

**Owner approval recorded (2026-11-30).**

- **DM-111 APPROVED:** independent append-only continuity evidence for registry advancements; independently controlled witnesses/evidence repositories; monotonic latest-head proof; quarantined restore; no self-bootstrap from the journal/backup under examination; fail-closed on uncertainty. Total evidence loss cannot authorize rollback; emergency re-genesis requires a new authority generation and invalidation of all prior-generation keys/commands under a separate procedure.
- **DM-112 OPTION C APPROVED as detailed-design direction:** hybrid Recovery Gate/registry enforcement point plus separately administered witness/evidence domains. The PREPARED → registry compare-and-set → witness COMMITTED → final acknowledgement sequence is a candidate protocol requiring further design and proof; it is not assumed atomic.

Deferred: witness count/quorum, provider, cloud account, storage/geography, exact receipt/commit protocol, algorithms/serialization, RTO/RPO, SLOs, named operators and emergency re-genesis quorum/anchors.

Binding DM-111 contract and DM-112 assessment: `docs/design/F1_STAGE8_B9_REGISTRY_DISASTER_RECOVERY_PROPOSAL.md`; `docs/design/F1_STAGE8_B9_REGISTRY_AND_WITNESS_TOPOLOGY_ASSESSMENT.md`.

**Status:** architecture approved; implementation/provider selection unauthorized. B9 remains OPEN. Feature Flag remains OFF.

## 20. F1 Stage 8 — DM-113 Registry/Witness commit and reconciliation protocol

**Status:** APPROVED BY OWNER; binding architecture contract. (Historical status superseded by Decision 21.)

Proposed sequence: stable immutable `advancement_id` → durable Witness PREPARED receipt → Registry monotonic compare-and-set and durable commit receipt → Witness COMMITTED receipt → final success only after independent verification of all records.

Recommend one unresolved advancement per authority generation. Retries reuse the same ID and exact request; changed semantics under the same ID fail. A lost response or unknown commit outcome is reconciled by querying both durable systems. No timeout means abort; no Registry-only commit means success. Any ambiguity, contradiction or unavailable dependency keeps the gate closed.

DM-113 adds crash/retry/concurrency/recovery tests and integrates with the existing DM-108/DM-110 revocation order. It does not choose algorithms, receipt schema, witness count/quorum, provider, storage topology, SLO/RTO/RPO or operators.

Document: `docs/design/F1_STAGE8_B9_REGISTRY_WITNESS_COMMIT_RECONCILIATION_PROTOCOL.md`.

**No implementation authorized.** B9 OPEN; Feature Flag OFF.

## 21. F1 Stage 8 — DM-113 APPROVED; architecture decisions closed

Owner approval recorded 2026-11-30 by explicit delegation to the architecture lead.

- Phase 1 requires two independently administered Witness domains, **both required (2-of-2)**. Both PREPARED receipts precede Registry CAS; both COMMITTED receipts follow verification of the same Registry receipt. No fallback, majority/degraded success or silent substitution.
- Stable immutable advancement_id and exact-payload idempotency; conflicting reuse fails closed.
- Linearizable Registry CAS per authority generation; durable authenticated lookup/read-after-write at Registry and both Witnesses.
- Versioned deterministic canonical serialization and domain-separated cryptographic binding; concrete vetted suite/library is an implementation security-review gate; no bespoke crypto.
- Unknown outcomes, unavailable/permanently lost Witness, missing receipts or conflicting heads remain unresolved and fail closed. No timeout abort or synthetic receipt.
- Dedicated restricted non-human reconciliation coordinator; separate Registry/Witness administrators and credentials.
- If a Witness cannot be restored with independently verified exact history, affected authority generation remains disabled; any re-genesis follows DM-109/DM-111 and separate approval.

Binding contract: `docs/design/F1_STAGE8_B9_REGISTRY_WITNESS_COMMIT_RECONCILIATION_PROTOCOL.md`.

**DM-113 status:** APPROVED; architecture-level decisions CLOSED. Provider, infrastructure, concrete crypto suite, operational SLO/RTO/RPO, named operators and isolated proof remain implementation/operational gates. B9 remains OPEN pending implementation and proof. Feature Flag OFF.

## 22. F1 Stage 8 — DM-114 APPROVED: Root Trust Governance and Emergency Re-anchoring

**Status: APPROVED architecture contract; implementation remains gated.**

- Root private-key use: 2-of-3 independent custodians plus independent observer.
- Separate ERA: 2-of-3 recovery trustees plus independent observer; no personnel overlap with Root custodians; ERA only authorizes Root re-anchoring.
- ERA trust material is independently pinned at bootstrap and fingerprint-verified through two controlled channels. ERA loss/compromise has no self-replacement; affected authority generation remains disabled absent separately approved re-genesis.
- Emergency re-anchor: close gate/quiesce; preserve evidence; obtain ERA quorum; create new Root ID under Root quorum; independently verify fingerprint; atomically update verifier trust store; publish monotonic manifest; rebuild and verify authority state against journal/Registry/two Witnesses; isolated acceptance; separately authorize reopening.
- Manifest distribution may use multiple channels; no transport is trusted as root of authenticity. Atomic trust-store update and anti-rollback are mandatory.

Contract: `docs/design/F1_STAGE8_B9_ROOT_TRUST_GOVERNANCE_AND_EMERGENCY_REANCHORING_CONTRACT.md`. DM-109 refined, not weakened. Concrete cryptographic/threshold technology, provider, hardware, people/sites, operational targets and proof remain implementation gates. No implementation authorized; B9 OPEN; Feature Flag OFF.

## 23. F1 Stage 8 — DM-115 APPROVED: Witness independence and common-mode failure controls

**Status: APPROVED architecture contract; infrastructure qualification remains open.**

The two Witnesses must use distinct administrative and infrastructure control planes, separate identity/privileged access, storage, backup/restore, cryptographic identities and audit evidence, and distinct physical/region disaster domains. Registry/Recovery Gate is a third independent administration/recovery domain. Separate accounts/regions under one provider-wide super-admin are insufficient. No shared privileged identity can administer both Witnesses. Maintain a common-mode dependency register; no shared dependency may let one actor/control plane alter both histories. No 1-of-2 fallback.

Compromise/unverified loss of either Witness closes the gate; restore exact history only from independent evidence. If impossible, authority generation remains disabled.

Contract: `docs/design/F1_STAGE8_B9_WITNESS_INDEPENDENCE_AND_COMMON_MODE_FAILURE_CONTRACT.md`. Provider/accounts/regions/operators/network/storage and SLO/RTO/RPO remain qualification gates. B9 OPEN; Feature Flag OFF.


## 24. F1 Stage 8 — DM-116 APPROVED: Final B9 execution-readiness and acceptance package

**Status: APPROVED documentation/acceptance baseline; B9 implementation and proof OPEN.**

Binding package: `docs/design/F1_STAGE8_B9_FINAL_EXECUTION_READINESS_AND_ACCEPTANCE_PACKAGE.md`.

The package establishes the DM-108…115 traceability matrix, distinct readiness dimensions, mandatory A–J dependency sequence, 20 mandatory acceptance test families, evidence provenance, severity/exception policy and 14 mandatory B9 exit criteria. Critical/High findings block closure; no exception may weaken the approved architecture. Quantitative SLO/RTO/RPO/capacity/alert thresholds must be derived from measured usage and risk, not invented.

DM-116 closes the architecture-to-acceptance documentation decision only. It does not authorize implementation, provider selection, key/secret operations, infrastructure, Staging/Production, schema/SQL/migrations, role/grants, restore, D4, deployment or Feature Flag changes. B9 remains OPEN; `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.
