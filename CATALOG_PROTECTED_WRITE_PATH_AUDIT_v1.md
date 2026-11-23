# PinMarket — Catalog Protected Write-Path Audit v1

**Status:** Initial static source audit; findings recorded for architecture review.  
**Reviewed branch:** `architecture/reconciliation-v3.2`  
**Reviewed head:** `1058e0c02ec472a219686b6fc73f14c6bf5eb825`  
**Scope:** Catalog governance metadata and protected Audit/Outbox write paths, including the Django service call sites and relevant PostgreSQL guards.  
**Non-authorization:** This document does not authorize application code changes, migrations, database provisioning, role/grant changes, key creation, deployment, merge, or PR readiness changes.

## 1. Executive summary

The current implementation has meaningful application-level controls and PostgreSQL integrity guards. The service layer already performs scope-aware authorization for role management, uses transaction boundaries, preserves role-assignment history, and appends Audit and Outbox records in the same transaction as the domain operation.

However, the current implementation is not yet ready to be placed behind the proposed least-privilege signed-write boundary without further contract work. The main gaps are:

1. `record_catalog_event()` remains a generic append API: action/event type and payload are not validated against a closed registry, Actor can silently become NULL, and entity/revision existence is not fully re-read and verified.
2. The first-admin bootstrap command is a separate privileged write path and emits an event absent from the current Django event/payload registry.
3. `CatalogScope` creation is protected by a Python ContextVar in normal ORM use, but Migration 0020 has no database INSERT guard for the table. Scope creation must be explicitly included in the privilege design.
4. Role-assignment INSERT protection relies on a transaction-local custom GUC. This is an application guard, not an authorization proof. It is safe against the tested Runtime SQL path only when Runtime has no direct DML privilege, as demonstrated by the disposable proof.
5. Audit Actor attribution can be erased by User deletion because the FK uses `SET_NULL`; the trigger explicitly permits this nullification.
6. Outbox delivery-state mutation has a database guard, but no Catalog Outbox dispatcher/write service was found in the inspected Catalog service modules. Its future database principal and allowed state transitions remain unspecified.

The disposable PostgreSQL CI result remains a valid **candidate mechanism PASS** for its tested assertions. It does not close these application integration and production acceptance gaps.

## 2. Protected-table write inventory

| Table | Current INSERT path | Current UPDATE path | Current DELETE path | Existing protection / gap |
|---|---|---|---|---|
| `catalog_catalogauditevent` | `record_catalog_event()`, reached from governance, media, publication, review and bootstrap paths | No application update path; PostgreSQL trigger permits only Actor FK nullification | Rejected by model and PostgreSQL trigger | Runtime must have no direct DML. No INSERT trigger validates event schema or authorization. |
| `catalog_catalogoutboxevent` | `record_catalog_event()` | Delivery fields are mutable under PostgreSQL trigger; no production Catalog delivery service was found in inspected service modules | Rejected by model and PostgreSQL trigger | Runtime must have no direct DML. A separate, narrow delivery writer contract is still needed. |
| `catalog_catalogroleassignment` | `grant_catalog_role()` and first-admin bootstrap | `revoke_catalog_role()` performs one-way active-to-revoked transition | Rejected | Model ContextVar plus transaction-local GUC INSERT guard; migration 0020 guards identity mutation/deletion; migration 0034 guards INSERT shape. Direct Runtime DML must remain revoked. |
| `catalog_catalogscope` | `get_or_create_catalog_scope()` and first-admin bootstrap | Rejected | Rejected | Model save requires ContextVar; migration 0020 rejects UPDATE/DELETE but does not install an INSERT guard. Runtime scope creation is not yet covered by the signed API contract. |
| `catalog_catalogpermission` | Versioned migrations / test fixture restoration | Rejected | Rejected | Migration 0033 permits only the canonical permission vocabulary on INSERT. Runtime DML should not be granted. |
| `catalog_catalogrolepermission` | Versioned migrations / test fixture restoration | Rejected | Rejected | Migration 0033 permits only the fixed canonical role-permission pairs on INSERT. Runtime DML should not be granted. |

### 2.1 CatalogAuditEvent and CatalogOutboxEvent

The single shared application append helper is `catalog/services/audit.py:45-135`.

It is decorated with `transaction.atomic` and creates the Audit and Outbox rows using the same event ID. Existing callers invoke it within domain transactions, preserving current synchronous atomicity. This is a useful invariant to retain.

The helper currently:
- validates only non-empty action/event-type strings and maximum lengths;
- accepts arbitrary JSON-serializable payload shapes (it does not require a JSON object);
- does not validate action/event-type pairs against a closed registry;
- does not validate event-specific required/forbidden payload keys;
- normalizes an unauthenticated or missing Actor to `None`;
- checks revision model/owner type and matching owner ID when a revision is supplied, but does not independently re-fetch both entity and revision to prove they still exist;
- accepts any persisted-looking entity instance with a non-null primary key when no revision is supplied; it has no aggregate allowlist for this path.

The database trigger from migration 0021 protects existing Audit rows from UPDATE/DELETE except for the explicit Actor-nullification case. It does not validate INSERT content. The Outbox trigger protects event identity/payload from mutation, prevents deletion, enforces monotonic attempt count and terminal-state immutability, and checks delivery-state shape. It does not establish the truth of the originating domain mutation or define a complete dispatcher authorization boundary.

### 2.2 CatalogRoleAssignment

The current grant/revoke services are in `catalog/services/authorization.py:228-316`.

Positive controls observed:
- target role is allowlisted;
- target user must be persisted and active;
- the target scope is locked before role-assignment checks;
- the actor must be authenticated, active, and hold `catalog.permission_manage` in the applicable target scope;
- active duplicate grants are idempotently returned;
- assignment identity fields are immutable;
- revoked rows cannot be reactivated;
- revocation locks the scope before the assignment;
- the last active GLOBAL CATALOG_ADMIN cannot be revoked;
- role mutation and Audit/Outbox append occur inside one transaction.

Remaining policy gap:
- the service has no explicit, durable delegation-ceiling rule describing which roles an actor may delegate, including whether CATALOG_ADMIN may delegate CATALOG_ADMIN within the same effective scope and how future role-permission changes must preserve non-escalation;
- self-grant is not an explicit product policy. Under the current mapping, only CATALOG_ADMIN has `catalog.permission_manage`; a same-scope self-assignment does not obviously widen scope, so a blanket prohibition should not be added without an explicit decision. The invariant to enforce is that a grant cannot expand the actor's own effective permissions or scope.

The Python context manager `catalog_assignment_write()` sets `pinmarket.catalog_assignment_write` using transaction-local `set_config`. Migration 0034's INSERT trigger checks that marker and validates the inserted row starts active without revocation metadata. The marker is caller-settable by a SQL session. It must never be treated as the security boundary. The security boundary is the absence of direct Runtime INSERT/UPDATE/DELETE privileges plus execution of only the fixed signed verifier API.

### 2.3 CatalogScope

Scope creation occurs in `get_or_create_catalog_scope()` and in `bootstrap_catalog_admin.py`.

The model-level `catalog_scope_write()` ContextVar protects normal model `save()` calls. Migration 0020 installs an immutable trigger for UPDATE/DELETE only; it does not install an INSERT guard. As a result, bulk/raw INSERT is not independently blocked by the database trigger. The current PostgreSQL privilege proof and signed-write contract focus on Assignment, Audit and Outbox, so they do not yet close the Scope creation path.

A decision is required:
- either scope creation becomes a dedicated, narrowly scoped signed verifier operation with its own scope/authorization checks; or
- scope creation is restricted to a separate owner/bootstrap workflow, and ordinary Runtime is explicitly denied the INSERT privilege.

The ordinary `get_or_create_catalog_scope()` service currently supports CATEGORY and ENTITY scope creation during application operation, so choosing the second option would require a deliberate service/API change.

### 2.4 Permission registry

The canonical permission vocabulary and role-permission bundles are intended to be versioned configuration, not runtime-managed data. Migration 0033 freezes UPDATE/DELETE and allows only a fixed set of canonical INSERT pairs (including test-database restoration behavior). No ordinary Catalog runtime service for changing these tables was found. Runtime must not receive DML privileges on either table.

## 3. Actual Audit/Outbox event call-site inventory

The following production paths were found in the reviewed branch:

| Caller | Action / event type | Aggregate / revision | Authorization or special condition |
|---|---|---|---|
| `get_or_create_catalog_scope` | `CATALOG_SCOPE_CREATED` / `catalog.governance.scope_created.v1` | CatalogScope | `catalog.permission_manage` in the target scope; GLOBAL creation is rejected in this service |
| `grant_catalog_role` | `CATALOG_ROLE_GRANTED` / `catalog.governance.role_granted.v1` | CatalogScope | Active target; exact-scope `catalog.permission_manage`; duplicate active grant handling |
| `revoke_catalog_role` | `CATALOG_ROLE_REVOKED` / `catalog.governance.role_revoked.v1` | CatalogScope | Exact-scope `catalog.permission_manage`; immutable assignment; last GLOBAL admin guard |
| `add_catalog_media_usage` | `CATALOG_MEDIA_USAGE_ADDED` / `catalog.media.usage_added.v1` | Catalog identity + exact owner revision | `catalog.media_manage`; draft revision; asset rights/readiness/derivative ownership |
| `remove_catalog_media_usage` | `CATALOG_MEDIA_USAGE_REMOVED` / `catalog.media.usage_removed.v1` | Catalog identity + exact owner revision | `catalog.media_manage`; published usage immutable |
| `create_catalog_publication_group` | `PUBLICATION_GROUP_CREATED` / `catalog.publication_group.created.v1` | CatalogPublicationGroup | Every exact member revision is approved PUBLISH and permission-checked |
| `publish_catalog_publication_group` | `REVISION_PUBLISHED` / `catalog.revision.published.v1` per revision | Catalog identity + exact revision | Approved request, dependencies, exact member, and `catalog.publish` per revision |
| `publish_catalog_publication_group` | `PUBLICATION_GROUP_PUBLISHED` / `catalog.publication_group.published.v1` | CatalogPublicationGroup | Group and all members transition atomically |
| `submit_catalog_revision` | `REVISION_SUBMITTED` / `catalog.revision.submitted.v1` | Catalog identity + exact revision | `catalog.submit_review` or `catalog.merge_request`; DRAFT revision |
| `start_catalog_review` | `REVIEW_STARTED` / `catalog.review.started.v1` | Catalog identity + exact revision or lifecycle identity | `catalog.review`; request SUBMITTED |
| `decide_catalog_review` | `REVIEW_APPROVE` or `REVIEW_REJECT` / `catalog.review.approve.v1` or `catalog.review.reject.v1` | Catalog identity + exact revision or lifecycle identity | `catalog.review` and `catalog.approve`; independent reviewer and approval rules |
| `decide_catalog_review` | Product/Model/Variant RETIRED or RECOVERED event family | Product, ProductModel or ProductVariant identity | Two-person lifecycle approval; exact identity-chain locks |
| `withdraw_catalog_review` | `REVIEW_WITHDRAWN` / `catalog.review.withdrawn.v1` | Catalog identity + exact revision or lifecycle identity | Submitter-only; allowed request state |
| `submit_catalog_identity_lifecycle` | Product/Model/Variant RETIRE/RECOVER submitted event family | Product, ProductModel or ProductVariant identity | `catalog.submit_review` plus `catalog.retire` or `catalog.recover`; two approvals |

**Additional path omitted from the current contract registry:** `bootstrap_catalog_admin.py` emits `CATALOG_ADMIN_BOOTSTRAPPED` / `catalog.governance.admin_bootstrapped.v1`, with payload keys `assignment_id` and `user_id`. It is a one-time privileged bootstrap operation, not an ordinary Runtime grant. It must be explicitly represented in the event registry and in the bootstrap threat/privilege model, or explicitly moved to a separate owner-only audit mechanism.

The event registry must also model CatalogScope and CatalogPublicationGroup as explicit aggregate types. They are not Product-like Catalog identities and must not be accepted through a generic `catalog.*` label rule.

## 4. Findings and required decisions

### CPW-01 — Generic Audit/Outbox append contract is not closed (HIGH)

**Evidence:** `catalog/services/audit.py:45-135`.

**Required:** Replace free-form action/event/payload acceptance with a versioned closed event registry. Each entry must define exact action, event type, aggregate type, optional revision type, required and optional payload keys, types, bounds, and semantic cross-checks. Reject unknown keys and mismatched action/event pairs. Preserve event ID idempotency by comparing the complete semantic envelope, not a partial field subset.

### CPW-02 — Actor attribution is optional and can be erased (HIGH)

**Evidence:** `catalog/services/audit.py:23-24,75`; `catalog/models/governance.py:247-279`; migration 0021.

**Required:** Require an authenticated active Actor for user-originated events. System events must use an explicit, narrowly allowlisted system principal/type; never silently coerce an invalid Actor to NULL. Decide and implement an immutable Actor snapshot (for example, actor type + stable user ID and any required historical display reference) so User deletion cannot erase audit attribution. Keep any privacy/deletion policy separate from the immutable event's provenance.

### CPW-03 — Aggregate and revision existence/truthfulness are not proven by the current helper (HIGH)

**Evidence:** `catalog/services/audit.py:27-42,64-75`.

**Required:** Resolve aggregate and revision using a closed model registry and re-read them inside the transaction. Verify exact revision ownership and status, plus event-specific linkage to the authoritative state transition. PublicationGroup and CatalogScope require explicit aggregate-specific validation. Do not accept arbitrary model labels or positive IDs as sufficient evidence.

### CPW-04 — Bootstrap is missing from the signed event registry (MEDIUM)

**Evidence:** `catalog/management/commands/bootstrap_catalog_admin.py:22-53`; current `DJANGO_SIGNED_CATALOG_WRITE_CONTRACT_v1.md) event inventory.

**Required:** Define bootstrap as a separate owner/migrator-only one-time operation with explicit preconditions, no Runtime capability, one-time serialization, and a registered audit event. Confirm whether its Audit/Outbox append uses the same verifier API or a controlled bootstrap-only owner path.

### CPW-05 — CatalogScope INSERT is not covered by a database-level protected-write boundary (HIGH)

**Evidence:** `catalog/models/governance.py:11-49,135-160`; migration 0020 only installs UPDATE/DELETE immutability for CatalogScope.

**Required:** Decide whether Runtime may create CATEGORY/ENTITY scopes. If yes, add a dedicated signed verifier API that checks actor state, `catalog.permission_manage`, exact scope target, allowed scope shape, uniqueness and replay. If no, remove runtime scope creation and make it an owner-only operation. Direct Runtime DML must not be used as the substitute.

### CPW-06 — Role assignment GUC is not an authorization credential (HIGH)

**Evidence:** `catalog/models/governance.py:16-40`; migration 0034.

**Required:** Retain the GUC only as a defense-in-depth application context marker. Do not rely on it to authenticate a service. Revoke Runtime direct DML on the table; expose only the fixed signed grant/revoke verifier API. The verifier must independently re-read actor, target, scope and assignment state and enforce the delegation invariant.

### CPW-07 — Delegation ceiling and self-grant policy are not explicit (HIGH)

**Evidence:** `catalog/services/authorization.py:228-268`; role-permission registry in migration 0033.

**Required:** Define a delegation ceiling based on the actor's effective permissions and scope. State whether same-scope CATALOG_ADMIN delegation is permitted and whether redundant self-assignment is rejected. The invariant is no expansion of the actor's own effective permissions or scope. PostgreSQL must derive/check this from current permission bundles and assignments, not trust a signed caller assertion. Changes to role-permission bundles must be treated as security-policy changes.

### CPW-08 — Outbox delivery writer and transition contract are unspecified (MEDIUM)

**Evidence:** `catalog/models/governance.py:282-327`; migration 0021; no dispatcher/update service found in the inspected `catalog/services` modules.

**Required:** Before enabling delivery, define the delivery principal, whether it updates via a dedicated function or narrowly granted worker role, allowed status transition graph, retry/lease ownership, concurrency behavior, and terminal-state semantics. Runtime's signed append capability must not imply permission to mutate delivery state.

### CPW-09 — Scope, bootstrap and registry writes must be included in the protected-table matrix (MEDIUM)

**Evidence:** migration 0020, migration 0033, bootstrap command, and current proof/decision documents.

**Required:** Expand the protected-table privilege matrix beyond Assignment/Audit/Outbox to include Scope creation and the Permission/RolePermission registry. Mark which tables are migration-only, bootstrap-only, signed-runtime, or worker-owned. Test effective privileges for each role.

## 5. Transaction and lock-order invariants to preserve

Current service behavior provides useful consistency properties:

- Scope creation, role grant/revoke, and their Audit/Outbox append are transaction-scoped.
- Grant/revoke lock the scope before role-assignment rows.
- Publication acquires domain identity/revision/dependency locks before permission checks that lock role assignments.
- Lifecycle review similarly acquires identity-chain locks before role-assignment permission checks.
- Audit and Outbox rows share an event ID and are created in the same transaction as the originating service operation.

The signed adapter must use the active Django connection and current transaction. It must not open another connection, commit independently, move the append to an asynchronous Governance worker, or acquire locks in an order that inverts the existing domain protocol.

## 6. Reconciliation with the PostgreSQL proof

The disposable proof establishes, for its tested role grants and routines:
- Runtime direct DML denial on the tested Assignment, Audit and Outbox tables;
- tested resistance to GUC spoofing because Runtime lacks direct DML privileges;
- rejection of tested forged, altered, expired and replayed envelopes;
- atomic grant/revoke/event writes and rollback behavior.

It does not establish:
- Django calls a signer/verifier adapter;
- the real Django service authorization decision is required before a signature can be obtained;
- complete event/action/payload/aggregate validation;
- CatalogScope INSERT denial or a safe Scope creation API;
- bootstrap-path integration;
- production signer custody, key rotation, revocation and incident response;
- Outbox delivery-worker privileges;
- full application privilege compatibility or concurrency/deadlock behavior.

The current target direction remains the signed, narrowly scoped Runtime-callable verifier APIs documented in `POSTGRES_PRIVILEGED_WRITE_BOUNDARY_DECISION_v2.md`, under the explicitly limited threat model of arbitrary SQL execution as the Runtime database identity. Full Django-process compromise is outside that documented boundary unless a separately isolated signer is added.

## 7. Required next sequence

1. Complete a repository-wide search for direct ORM, bulk, raw SQL, admin, command, task and migration writers of the protected tables; classify production writers separately from fixtures/tests.
2. Freeze the event/action/aggregate/payload registry, including the bootstrap event and exact special aggregate types.
3. Decide Actor snapshot/retention semantics.
4. Decide Runtime versus owner-only CatalogScope creation and add it to the protected privilege matrix.
5. Finalize delegation ceiling and self-grant policy.
6. Specify the Outbox delivery writer boundary before enabling dispatch.
7. Freeze canonical envelope, replay, expiry, key ID, rotation and signer custody requirements.
8. Implement the Django adapter and PostgreSQL verifier only after the above decisions are closed.
9. Test every positive and negative path under the actual least-privilege Runtime login, including concurrent grant/revoke, publication, lifecycle and forced rollback.

## 8. Status

This is an initial static audit of the current reconciliation branch and the identified Catalog services/models/migrations. It is not yet a complete repository-wide proof that no other writer exists. The next audit pass must complete the repository-wide search and test-fixture/admin/task classification before the write inventory is marked exhaustive.

No application code, migration, database, database role, grant, credential, key, deployment setting, or production data was changed by this audit.


## 9. Supplemental repository-path and proof-coverage pass

A second read-only pass inspected the Catalog service modules, Catalog models, management command, test helpers, Catalog test modules, Measurement/Media service modules, and the non-Catalog Python paths changed by PR #2.

- No additional production caller of `record_catalog_event()` was found beyond the service/helper and bootstrap paths listed in §3.
- Direct test-fixture creation of CatalogScope and CatalogRoleAssignment occurs in `catalog/test_helpers.py` and Catalog test modules under the explicit test write contexts. These are test fixtures, not production service entry points.
- The PostgreSQL proof driver references protected-table privilege assertions for `catalog_catalogroleassignment`, `catalog_catalogauditevent`, and `catalog_catalogoutboxevent`. It asserts Runtime has SELECT-only access to Assignment and no direct DML on those three tables; it gives the verifier SELECT/INSERT (not UPDATE/DELETE) on Audit/Outbox.
- The proof's ORM and raw-SQL GUC-spoof tests target CatalogRoleAssignment. The proof's privilege assertion query does not include `catalog_catalogscope`, `catalog_catalogpermission`, or `catalog_catalogrolepermission`.
- The proof verifier API is a single fixed SQL routine for the tested signed operations; the proof does not define a scope-creation operation or the one-time bootstrap command.

This strengthens the conclusion that the proof is correctly scoped to the three tested protected tables, but it must not be described as a complete Catalog Governance privilege matrix. Scope and registry privilege coverage must be added explicitly or documented as owner/migration-only and tested under the corresponding principals.

**Coverage boundary:** this pass covers the changed Catalog/Measurement/Media Python paths and the non-Catalog Python paths included in PR #2's changed-file list. It is not a guarantee that no untouched file elsewhere in the repository can write these tables. The final acceptance inventory still requires a repository-wide search against the complete branch tree and a test under the actual least-privilege Runtime login.


### CPW-10 — Delegation provenance and grantor-revocation semantics are not modeled (HIGH)

**Evidence:** `CatalogRoleAssignment` stores `created_by` but has no reference to the exact assignment (or assignments) that authorized the grant. `CatalogScope` has no creator/delegation lineage. `grant_catalog_role()` checks that the actor currently has `catalog.permission_manage` in the target scope, but does not persist which authority assignment justified the grant.

**Impact:** The system can record who created a role assignment, but it cannot later prove which scope grant authorized that delegation or decide whether a delegated assignment should survive when the grantor's authority is revoked. This matters because a CATEGORY administrator can create a narrower ENTITY scope and grant another user a role there; that new assignment is independent and can remain active after the original CATEGORY assignment is revoked.

**Required decision:** Explicitly choose one of these lifecycle policies:
- **Independent delegation (simpler):** once granted by an authorized actor, the target assignment remains active until explicitly revoked; revoking the grantor does not cascade. The grant audit must preserve the grantor and the exact authorization scope used at grant time.
- **Lineage-bound delegation (stronger revocation semantics):** every grant records its authorizing assignment/delegation parent, and revoking or expiring that authority invalidates descendants according to a defined cascade/review protocol. This requires schema, locking and concurrency design.

Do not implement implicit cascading or claim revocation inheritance without persisted lineage. The verifier must enforce the selected policy, and the policy must be reflected in the grant/revoke audit payload.
