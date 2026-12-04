# PinMarket — Product Create v1 Architecture Decisions

**Status:** Accepted for the disposable proof increment  
**Branch:** `architecture/reconciliation-v3.2`  
**Decision scope:** Resolve the two policy questions blocking the signed `PRODUCT_CREATE` operation contract.  
**Authority:** Project owner delegated routine architecture approvals to the assistant, with conservative risk review.

## D-PRC-001 — Category eligibility

**Decision: Option C — existing Category identity.**

A signed Product-create command may target any existing Category identity. It does not require a published CategoryRevision, a leaf Category, or a separate `is_active` flag.

Rationale:
- The current Category identity model has no `is_active` Boolean.
- Category creation intentionally creates the identity before a CategoryRevision exists.
- Existing Product/category-history tests create a Product immediately after Category identity creation.
- The current `create_product()` service locks and authorizes the Category but does not call `validate_published_leaf_category()`.

The verifier must lock and re-read the Category row and reject a missing target. Any future restriction to published or leaf Categories is a separate policy change and must update both Django and PostgreSQL contracts.

## D-PRC-002 — Audit and Outbox

**Decision: preserve the current no-Audit/no-Outbox behavior for this increment.**

Product creation will not emit a new Catalog Audit or Outbox event in v1.

Rationale:
- The current `create_product()` service does not call `record_catalog_event()`.
- The current signed event registry does not define a `PRODUCT_CREATED` event.
- The signed-command ledger/outcome and immutable INITIAL Category-assignment history provide operation/replay evidence without inventing a new event contract.

A future `PRODUCT_CREATED` event requires a separate registry decision specifying action/event identity, aggregate, exact payload, before/after state, delivery semantics, and rollback behavior.

## Consequences and implementation constraints

1. Freeze `PRODUCT_CREATE` as operation code 9 only when Python and PostgreSQL envelope parsers accept the same closed registry.
2. The signed target is `CATEGORY(category_id)`; the signed Scope is the narrowest currently qualifying active authority: ENTITY(Category) before CATEGORY(Category) before GLOBAL, with Assignment PK as the stable tie-breaker. All candidate Assignments are locked in PK order before selection, matching the project-wide delegation boundary policy.
3. No caller-supplied Product ID or history ID is accepted. PostgreSQL allocates both and persists them in the command outcome.
4. Exact replay returns the original Product ID and INITIAL history ID; no second Product or history row is created.
5. The operation remains a disposable proof until synthetic PostgreSQL authorization, privilege, rollback, and concurrency tests pass.
6. No production migration, actual Catalog verifier DDL, Runtime grant/credential change, deployment, or merge is authorized by this decision.

## Status

D-PRC-001 and D-PRC-002 are resolved for the first signed Product-create increment. D-PRC-003 below records the project-wide least-privilege Scope-selection rule that governs the signed authority binding.


## D-PRC-003 — Effective authority Scope selection

**Decision: choose the narrowest currently qualifying active Assignment, then use Assignment PK as the stable tie-breaker.**

Precedence is:
1. `ENTITY` for the exact Category identity;
2. `CATEGORY` for that Category;
3. `GLOBAL`.

Before resolving the winner, lock every candidate Assignment (active and inactive) once in ascending PK order. The winner must be active and grant `catalog.edit_draft`. This follows the project-wide Catalog delegation boundary invariant and the existing `_permission_assignment_rank()` / `require_catalog_permissions()` implementation. It supersedes the earlier Product-create draft wording that selected the first qualifying Assignment solely by PK.

The Django locked helper and PostgreSQL verifier must use exactly this precedence and tie-breaker. The signed envelope binds the selected Scope row's actual type and ID; the target Category ID remains a separate signed target.
