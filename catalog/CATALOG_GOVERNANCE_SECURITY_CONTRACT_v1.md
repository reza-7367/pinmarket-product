# Catalog Governance Security Contract v1

**Status:** implemented Django service contract; focused PostgreSQL CI verified on 2026-11-21.  
**Scope:** Catalog role assignment and scope-management services. This document does not approve production deployment or signed-command integration.

## 1. Authorization baseline

Catalog authorization is deny-by-default and is evaluated against active role assignments, the immutable role-permission registry, and the requested scope.

Supported scope types:

- `GLOBAL`: applies across the Catalog.
- `CATEGORY`: applies only to the exact Category.
- `ENTITY`: applies only to the exact Catalog identity.

For an ENTITY target, a manager may derive authority from the exact ENTITY scope, its parent CATEGORY scope (where one exists), or GLOBAL scope. For a CATEGORY target, authority may come from the exact CATEGORY scope or GLOBAL scope. A GLOBAL target requires GLOBAL authority.

When multiple management assignments match, the service selects and locks the narrowest authority in this order:

1. Exact ENTITY scope.
2. Parent CATEGORY scope.
3. GLOBAL scope.

For CATEGORY targets, exact CATEGORY precedes GLOBAL. This is deliberate: a broader assignment must not silently replace a narrower current authority when deciding what that actor may delegate.

## 2. Role grant invariants

The Django `grant_catalog_role()` service enforces all of the following:

- The requested role must be in the closed `CatalogRole` registry.
- The target user must exist and be active.
- The actor must be authenticated, active, and hold current `catalog.permission_manage` authority for the exact target scope.
- Self-grants are forbidden, including attempts by a global administrator to grant a role to their own account.
- The granted role's complete permission set must be a subset of the selected authority assignment's permission set. A manager cannot delegate a permission they do not currently hold.
- Existing active assignments are returned idempotently; a revoked historical assignment is never reactivated. A later grant creates a new assignment row.
- The assignment's user, role, scope, creator, and creation time are immutable.

The authority assignment row is locked while the service evaluates the grant. Scope locking precedes assignment locking, consistent with the governance service's established lock order.

## 3. Role revoke invariants

- The actor must hold current `catalog.permission_manage` authority for the assignment's exact scope.
- Scope and assignment rows are locked before mutation.
- A revoked assignment remains in history and cannot be reactivated.
- The last active GLOBAL `CATALOG_ADMIN` assignment cannot be revoked.
- Repeated revocation is idempotent and does not create a second revoke event.

## 4. Atomic mutation, Audit, and Outbox

Grant and revoke execute inside Django database transactions. The role assignment mutation and its corresponding immutable `CatalogAuditEvent` and `CatalogOutboxEvent` are part of the same transaction.

If Audit/Outbox recording raises an exception, the role mutation must roll back as well. The focused tests explicitly inject such a failure for both grant and revoke and assert that:

- no partial role-state change remains;
- no partial Audit row remains;
- no partial Outbox row remains.

Successful governance mutations record the assignment identity, user, role, scope, and before/after state in the event payloads.

## 5. Verification evidence

GitHub Actions run `44934223439` on commit `2af17b2d71cefb918246d03e6e5d434eb88b88d8` passed the targeted PostgreSQL test job:

- 24 tests passed in `catalog.test_governance`.
- Django system checks reported no issues.
- `makemigrations --check --dry-run` reported no changes.
- New regressions cover self-grant denial, delegation-ceiling enforcement, grant rollback on Audit/Outbox failure, and revoke rollback on Audit/Outbox failure.

This is focused evidence for the Django service layer, not a full Catalog/Measurement regression result.

## 6. Boundary with the signed-command proof

The disposable PostgreSQL Ed25519 proof now demonstrates end-to-end signed ROLE_GRANT and ROLE_REVOKE operations through the atomic replay-consume API. On PostgreSQL 18.7 / pgsodium 3.1.11, GitHub Actions run `44936571234` on commit `c684df7776249c83c0acd8093f8d0c825b2cd656` passed.

The passing disposable proof re-evaluates current actor/target/scope/authority and delegation rules, applies the fixture assignment mutation, appends the corresponding Audit and Outbox records, and records the durable outcome within one transaction. It verifies exact retry idempotency, permission revocation, Runtime least privilege, and rollback after failures injected after the domain mutation, after Audit insertion, and after Outbox insertion. The run finished with eight command/nonce/outcome rows and four paired role-mutation Audit/Outbox events.

Therefore:

- Django governance services have the behavior described in Sections 1–4; their targeted PostgreSQL suite separately passed 24 tests in run `44934223439`.
- The Ed25519 proof now has end-to-end disposable signed role-grant/revoke mutation evidence.
- This is still a proof schema, not the production Django Catalog tables or ORM services. It does not establish production database grants, migrations, or cutover.
- Generic `AUDIT_OUTBOX_APPEND` remains a fixed synthetic replay fixture/no-op and is not an implemented production event operation.
- Signed-command-to-Django integration, production signer custody, replay retention policy, production database grants, migrations, deployment, merge, and cutover remain separate approval gates.

No development or production database was modified by the proof or the CI runs.
