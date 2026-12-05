# Catalog Next Acceptance Stage — Lock-Order Closure and Governed Category Transfer

**Repository:** `reza-7367/pinmarket-product`  
**Branch:** `feature/f1-provisioning-installer`  
**Status:** NEXT CATALOG ACCEPTANCE STAGE IDENTIFIED — implementation must follow the gates below  
**Checkpoint:** 2026-12-05  
**Authority:** `CATALOG_MASTER_ROADMAP.md`, approved Category identity/transfer contracts, protected-write audit v2, and the current source tree.

> This is a stage-navigation and implementation-readiness record. It does not create a new product decision, weaken any security contract, or authorize database roles/grants, credentials, production keys, deployment, D4, or feature-flag changes.

## 1. Stage selection

The next Catalog capability to close is **governed Product Category Transfer and its protected-write boundary**. It is the next direct blocker after the already verified DM-118 SaleUnit ownership work.

Do not begin by writing the transfer service immediately. The approved transfer contract depends on a consistent lock protocol across Category hierarchy, Product identity, publication, revision editing, governance assignments, and database triggers. The current source contains read-only transfer helpers and the aggregate/decision models, but not the complete SUBMIT / DECIDE / APPLY workflow or a signed PostgreSQL transfer operation.

The stage is therefore sequenced as:

1. Reconcile and freeze the current cross-service lock graph using the latest source, triggers, FK effects, and existing concurrency evidence.
2. Add only missing independent-connection PostgreSQL schedules; reuse successful existing evidence rather than repeating it.
3. Implement the Django SUBMIT / DECIDE / APPLY orchestration against the approved transfer contract.
4. Implement and verify the typed signed PostgreSQL operation boundary and real-schema adapter path under the approved cryptographic/key-custody constraints.
5. Close the transfer acceptance matrix, then continue the remaining protected-write operations (including signed CATEGORY/ENTITY Scope creation) in dependency order.

## 2. What already exists in the active branch

### 2.1 Category identity and history foundations

- `Product.category` is the authoritative current Category identity. Ordinary ProductRevision creation must not reclassify Product.
- `ProductCategoryAssignment` records initial assignment and transfer history; its model rejects update/delete.
- `ProductCategoryTransfer` and `ProductCategoryTransferDecision` models exist.
- The transfer aggregate constrains source and target to differ, has a single open request per Product, and has explicit SUBMITTED / APPROVED / REJECTED / STALE / COMMITTED states.
- Decisions are append-only at the model boundary, one per side, and one per reviewer per transfer.
- Existing database guards and focused tests cover important invariants including current published leaf eligibility, exact source/target category authority, distinct reviewers, submitter separation, revoked authority, and immutable history.

### 2.2 Existing Category Transfer service surface

`catalog/services/category_transfer.py` currently exposes only:

- `lock_category_transfer_endpoints()`: locks both endpoint Category identities in ascending PK order.
- `validate_published_leaf_category()`: checks the target's current published revision, fail-closed malformed hierarchy state, and current published children.

The module explicitly states that these helpers do not mutate Product.category. There are no complete service entry points for SUBMIT, DECIDE, or APPLY in this module.

### 2.3 Event and Audit foundations

- `catalog/services/event_registry.py` already defines closed event specs for transfer submitted, source approved, target approved, rejected, and committed events.
- `catalog/services/audit.py` already performs semantic cross-checks for transfer aggregate IDs, decision rows, and the final ProductCategoryAssignment history row.
- These application-level registries and checks do **not** mean that the signed PostgreSQL verifier currently enforces the same semantics. The protected-write audit explicitly keeps that verifier boundary open.

### 2.4 Existing evidence — do not repeat without a reason

`catalog/test_category_transfer.py` contains focused model/guard/helper tests for:
- initial assignment history and append-only behavior;
- two exact side approvals by distinct reviewers;
- non-leaf target rejection;
- GLOBAL authority not substituting for category-side authority;
- submitter self-approval denial;
- published leaf eligibility and malformed/current-child cases;
- sorted endpoint lock helper behavior;
- revoked first-approval and revoked submitter authority.

These tests do not prove a complete service workflow, atomic APPLY, signed verifier behavior, actual Runtime direct-DML denial, or the full cross-service lock graph.

## 3. Lock-order gate — must close before transfer service implementation

The approved transfer contract requires:

- Transfer: sorted source/target Category identity locks → Product identity → transfer aggregate/request/decision → exact authority Assignment rows.
- Category parent-edge creation: child and parent Category identity locks in sorted order, with matching PostgreSQL enforcement.
- Publication: group/request/member revision rows → sorted affected Category identities → dependent endpoint revisions → Product-family identities → permission Assignments.
- ProductRevision creation retains BrandRevision → Product identity and must not acquire Category locks after Product.
- All authority must be re-read under the agreed locks. Moving permission checks earlier is not an acceptable fix.

### 3.1 Reconciliation rules

The older lock-order audit contains findings that later sections explicitly corrected or reclassified. Do not reopen those stale claims. In particular:

- CategoryAttribute creation and ProductRelationship editing were later reclassified against the corrected current source.
- The alleged MeasurementUnit published-revision inversion was retracted because the paths lock different revision rows.
- The pinned ProductVariantRevision lock in VariantPackage revision creation was identified as unnecessary and scheduled for removal.
- Relationship endpoint revision sort-key alignment, publication owner-identity locks, attribute-value choice order, GTIN request/approval order, and media-removal owner-lock order have later correction records and concurrency-test evidence.

Before implementation, inspect the current branch source rather than treating the first audit snapshot as current truth. Reconcile the later evidence in sections 14–18 of `CATALOG_SCOPE_CREATE_OPERATION_V1.md` / the protected-write audit trail, and verify which commit/test result actually covers the active branch.

### 3.2 Residual lock and privilege questions

The current protected-write audit still identifies trigger-level lock behavior that differs from Django service lock order for direct SQL writes, including MediaUsage deletion, AttributeValueChoice guards, and GTIN approval. The target Runtime identity must not be allowed to bypass the reviewed service/verifier boundary with direct DML.

The lock-graph gate is not closed until:
1. every current `select_for_update` path and material row-locking trigger is inventoried;
2. FK/cascade/unique-index and trigger-induced locks are included;
3. every conflicting path has one documented lock order;
4. missing two-connection PostgreSQL schedules pass without deadlock or partial state;
5. actual least-privilege Runtime denial is proven on the real migrated schema, not inferred from synthetic grants.

No production role/grant change is part of this stage. Disposable proof and real Runtime-login acceptance are separate.

## 4. Transfer implementation contract

The implementation must follow `CATALOG_GOVERNANCE_PROTECTED_OPERATION_CONTRACT_v1.md` exactly.

### SUBMIT

- Authenticate an active actor.
- Read Product's source Category optimistically; never accept source Category from caller input.
- Lock source and target Category identities in sorted PK order, then Product.
- Re-read the source Category and reject/retry if stale.
- Verify the submitter's source-category edit authority.
- Validate the target is distinct, active, current-published, and a leaf under the locks.
- Create immutable transfer request and append the submission Audit/Outbox event atomically.

### DECIDE

- Read immutable source/target IDs optimistically.
- Lock both Category identities in sorted order, then Product, then request/decision rows, then exact authority Assignments.
- Revalidate Product source and request state.
- Require exact source- or target-Category CATALOG_ADMIN authority with `catalog.permission_manage`.
- Enforce one decision per side, distinct reviewers, no submitter self-approval, no GLOBAL substitution, and current active authority.
- A single approval must never change Product.category. Rejection terminates the request.

### APPLY / COMMIT

- Lock Category endpoints → Product → request/decisions → exact authority Assignments.
- Revalidate source snapshot, target leaf state, both approvals, reviewer separation, and active authority.
- Atomically update Product.category, append exactly one transfer assignment-history row, and append matching Audit/Outbox events with stable event identity.
- Stale requests cannot overwrite later state; retries are idempotent.
- No Scope, role assignment, or unrelated identity is cloned, cascaded, revoked, or rewritten.

The signed command must bind the exact operation/version, Actor, Product, source/target Categories, transfer request, decision side/reviewer, authority Assignment/Scope IDs, event ID, nonce, issue/expiry times, and key ID. PostgreSQL must independently re-read and enforce the domain and authority state. The verifier must use the caller's existing Django connection/transaction and must not commit independently.

## 5. Acceptance gates

A stage is not DONE until all applicable gates pass:

| Gate | Required evidence |
|---|---|
| G1 — lock protocol | Current-source whole-tree and trigger/FK lock inventory, reviewed lock matrix, no unresolved inversion |
| G2 — concurrency | Independent-connection PostgreSQL schedules for parent-edge creation vs transfer, Category publication vs transfer, ProductRevision creation vs transfer, two transfers of one Product, grant/revoke vs decisions, and any remaining trigger conflicts |
| G3 — SUBMIT | Authorized and unauthorized actor, stale source, target eligibility, idempotency, atomic transfer + Audit/Outbox |
| G4 — DECIDE | Exact source/target authority, reviewer distinctness, self-approval denial, GLOBAL denial, revoked authority, stale/replay handling |
| G5 — APPLY | Exactly one Product category change and assignment history; both decisions revalidated; atomic rollback at each forced failure point |
| G6 — signed boundary | Typed canonical envelope, asymmetric key separation, exact event registry, nonce/replay/expiry, verifier-side state re-evaluation |
| G7 — Runtime boundary | Actual least-privilege Runtime cannot directly mutate protected tables or bypass via GUC/ContextVar; only exact verifier EXECUTE is allowed |
| G8 — real-schema adapter | Positive/negative Django-to-verifier operation on the actual migrated Catalog schema, independent connections, no synthetic-only proof |
| G9 — documentation | Update status ledger, decision register if applicable, this stage record, and root roadmap with commit and exact evidence |

Targeted tests are run after each code slice. A coherent Catalog/Measurement regression is run only when the implementation batch is ready. Do not run Full Suite or unrelated workflows.

## 6. Dependency and authorization boundaries

- The signed verifier/crypto boundary must use the approved asymmetric design and independent key custody; the historical HMAC proof is not sufficient evidence of private-key separation.
- B5 signer acceptance and Runtime session-table privileges are separate F1 gates and must be reconciled before claiming end-to-end signed Product Create readiness.
- Signed CATEGORY/ENTITY Scope-create operations 4/5 remain blocked until the complete lock graph, typed contract, verifier implementation, and actual Runtime-login tests are accepted.
- GLOBAL Scope/bootstrap remains owner/migrator-only.
- No key/secret provisioning, role/grant changes, production database operation, D4, Staging/Production deployment, or feature-flag change is authorized here.
- Keep `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.
- Inventory, Stores, Cart, Orders, Logistics, and shared-core integration remain outside this stage.

## 7. Immediate next action

Perform a **fresh read-only lock-order reconciliation against the current branch source**, with the output limited to:
1. current lock-taking Django service paths;
2. material trigger/FK/unique-index lock effects;
3. existing correction commits and independent-connection test evidence that can be reused;
4. genuinely unresolved conflicts and the exact minimal PostgreSQL schedules still needed.

Do not rerun already-passed tests. Do not implement transfer services or verifier DDL until this gate is closed. Once G1/G2 are satisfied, implement SUBMIT/DECIDE first, then APPLY through the signed verifier boundary.

## 8. Source documents

- `CATALOG_MASTER_ROADMAP.md` — canonical stage order and project checkpoint.
- `docs/design/CATALOG_GOVERNANCE_PROTECTED_OPERATION_CONTRACT_v1.md` — binding Category Transfer operation and lock semantics.
- `docs/decisions/CATALOG_IDENTITY_CATEGORY_AUTHORITY_DECISION_v1.md` — Product identity-level Category authority.
- `docs/reports/CATALOG_PROTECTED_WRITE_PATH_AUDIT_v2.md` — protected-table inventory and acceptance matrix.
- `docs/design/CATALOG_SCOPE_CREATE_OPERATION_V1.md` — operations 4/5 and prior lock-order reconciliation history.
- `docs/design/CATALOG_SIGNED_EVENT_REGISTRY_v1.md` — closed transfer event family.
- `docs/status/CATALOG_IMPLEMENTATION_STATUS.md` — implementation and test evidence ledger.
- `docs/decisions/CATALOG_COMMERCE_DECISION_REGISTER.md` — binding decision index and supersession.
