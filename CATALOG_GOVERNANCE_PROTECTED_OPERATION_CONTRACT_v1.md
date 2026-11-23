# PinMarket — Catalog Governance Protected-Operation Contract v1

**Status:** Architecture contract proposal based on owner-approved policy and repository audit; implementation not authorized  
**Branch:** `architecture/reconciliation-v3.2`  
**Related:** `CATALOG_PROTECTED_WRITE_PATH_AUDIT_v2.md`, `CATALOG_SIGNED_EVENT_REGISTRY_v1.md`, `DJANGO_SIGNED_CATALOG_WRITE_CONTRACT_v1.md`, `POSTGRES_PRIVILEGED_WRITE_BOUNDARY_DECISION_v2.md`

## 1. Purpose

This document closes the operation-class gaps that are not adequately described by the original three-table proof: Scope creation, first-admin bootstrap, immutable Actor provenance, and Outbox delivery. It defines the intended authority boundary without implementing code or database changes.

## 2. Protected operation classes

| Operation | Caller/principal | Runtime direct DML | Required verifier/owner path | Atomic side effects |
|---|---|---|---|---|
| Create CATEGORY/ENTITY Scope | Authorized Django governance service | Denied | Dedicated signed `create_catalog_scope` operation | Scope + Audit + Outbox |
| Create GLOBAL Scope / bootstrap first global ADMIN | Explicit owner/migrator bootstrap command | Denied | Owner/migrator-only bootstrap operation, not granted to Runtime | GLOBAL Scope + Assignment + Audit + Outbox |
| Grant Catalog role | Authorized Django governance service | Denied | Dedicated signed grant operation | Assignment + Audit + Outbox |
| Revoke Catalog role | Authorized Django governance service | Denied | Dedicated signed revoke operation | Assignment transition + Audit + Outbox |
| Append domain event | Authorized domain service | Denied | Dedicated signed event-append operation | Audit + Outbox with same event ID |
| Claim/deliver/retry Outbox | Dedicated delivery worker | Denied | Worker-only narrow delivery operations | Outbox delivery metadata/state only |
| Change Permission/RolePermission registry | Versioned migration/owner | Denied | Migration/owner only | Versioned registry change |

No operation accepts caller-selected table names, column names, SQL fragments, model labels, or arbitrary permission claims.

## 3. CATEGORY/ENTITY Scope creation

### 3.1 Policy

- Runtime application services may create CATEGORY and ENTITY scopes because these are normal governance operations.
- GLOBAL Scope creation is not a Runtime capability; it is restricted to the one-time bootstrap path.
- Scope identity is immutable after creation. Scope deletion is prohibited; assignments are revoked instead.
- A Scope create operation must append its Audit and Outbox event in the same transaction.

### 3.2 Django authorization

Before requesting a signature, the Django governance service must:

1. Authenticate the actor and require an active user.
2. Resolve the target from a closed type map and re-read it in the active transaction.
3. Validate exact scope type/target shape.
4. Lock the authority Assignment selected by the deterministic precedence: exact ENTITY, matching CATEGORY, then GLOBAL.
5. Require that the selected active Assignment's role currently grants `catalog.permission_manage`.
6. Bind the authority Assignment ID and Scope ID into the signed command and Audit evidence.
7. Acquire locks in the documented Scope/Assignment order and call the verifier through the same connection/transaction.

### 3.3 PostgreSQL verification

The verifier must independently:

- validate signature, operation literal, expiry, nonce, and replay state;
- lock and re-read the actor, target, Permission, RolePermission, authority Assignment, and authority Scope;
- recompute the same authority-selection precedence and exact-scope coverage;
- validate target existence and allowed scope shape;
- reject GLOBAL creation through this Runtime operation;
- enforce uniqueness and append the Scope-created Audit/Outbox event atomically.

The Runtime role has no direct INSERT/UPDATE/DELETE on `catalog_catalogscope`. The existing ContextVar and transaction-local GUC remain defense-in-depth only; neither is an authorization boundary.

### 3.4 Frozen wire-contract proposal (2026-11-22)

The operation-specific wire proposal for operations 4 and 5 is maintained in `CATALOG_SCOPE_CREATE_OPERATION_V1.md`. It fixes the meaning of the common envelope fields, operation/target allowlists, binary payload v1, authority provenance, deterministic authority precedence, proposed lock prefix, CREATED versus EXISTING outcomes, and acceptance tests. In particular, for these operations the common envelope `scope_id` means the selected authority Scope ID, while the new Scope ID is database-generated and returned in the durable outcome. This avoids conflating the authority boundary with the row being created.

This is a proposed contract only. The payload codec/parser, actual-schema verifier functions, Django adapter, Runtime grants, and real Runtime-login proof remain unimplemented. The lock prefix is subject to reconciliation against the complete current lock graph before SQL DDL.


**Category-resolution decision (resolved at architecture level; implementation pending):** adopt the identity-level current category authority in `CATALOG_IDENTITY_CATEGORY_AUTHORITY_DECISION_v1.md`. Product must have a required current Category identity from creation; ProductModel, ProductVariant, and VariantPackage resolve current category through their owning Product identity. ProductRevision.category_revision remains a historical immutable pin and cannot implicitly reclassify the Product. A category transfer is a separate two-sided governed operation with append-only assignment history. The Django resolver and PostgreSQL verifier must implement the same rule. The old draft-only NULL behavior is not an accepted target state.

## 4. First-admin bootstrap

### 4.1 Authority and preconditions

Bootstrap is a separate owner/migrator-only operation. The ordinary Runtime credential must not be able to invoke it or obtain a bootstrap signature.

The operation must:

- accept one explicitly selected user ID;
- require that user to be active and a Django superuser at execution time;
- lock the GLOBAL Scope serialization row (or an equivalent unique bootstrap control row);
- create/get the unique GLOBAL Scope;
- prove no active GLOBAL `CATALOG_ADMIN` assignment already exists;
- insert exactly one active Assignment with immutable history;
- append the registered `CATALOG_ADMIN_BOOTSTRAPPED` event;
- commit all effects in one transaction.

A retry after successful commit must detect that bootstrap has already occurred and must not create another assignment or duplicate event. Concurrent attempts must serialize and at most one may succeed.

### 4.2 Credential boundary

The management command must not silently use ordinary Runtime credentials for protected writes. The implementation must use an explicitly provisioned owner/migrator execution path, with credentials unavailable to web requests and ordinary Runtime SQL. No persistent credential, role, or secret is created by this design document.

## 5. Immutable Audit Actor provenance

### 5.1 Required model semantics

The live `actor` FK is a navigation convenience only. It must not be the historical source of truth.

The target Audit schema should include immutable provenance fields:

- `actor_type`: `USER` or `SYSTEM`;
- `actor_user_id_snapshot`: stable internal user ID for USER events, otherwise NULL;
- `actor_system_code`: allowlisted stable code for SYSTEM events, otherwise NULL.

A database check constraint must require exactly one actor representation:
- USER: positive `actor_user_id_snapshot`, NULL `actor_system_code`;
- SYSTEM: NULL `actor_user_id_snapshot`, non-empty allowlisted `actor_system_code`.

The existing nullable live FK may remain with `SET_NULL` for navigation, but deletion must never alter the immutable snapshot. Audit UPDATE/DELETE remains denied except that the optional live FK may be nulled without changing any snapshot or event field.

### 5.2 Actor validation

- User-originated events require a persisted, authenticated, active user at the time of the operation.
- Missing, inactive, anonymous, or invalid actors are rejected; they are never silently converted to SYSTEM or NULL.
- SYSTEM events require an explicit per-event allowlist and a dedicated system code; a missing user Actor is not sufficient.
- Actor snapshots are included in the signed envelope and covered by event idempotency comparison.

## 6. Outbox delivery boundary

No production dispatcher/update service currently exists. The append integration must not enable delivery.

### 6.1 Selected ownership model

Use a dedicated `pinmarket_outbox_worker` database login for the delivery process. It receives no direct INSERT/UPDATE/DELETE on Outbox or Audit. It may execute only narrow SECURITY DEFINER delivery routines with fixed search paths and schema-qualified references.

The Runtime role can append Outbox events only through the signed append verifier; it cannot claim or mutate delivery state.

### 6.2 State machine

The delivery contract is:

- `PENDING → PROCESSING`: atomic claim with lease token, lease expiry, and attempt increment; use `FOR UPDATE SKIP LOCKED` or an equivalent concurrency-safe claim.
- `PROCESSING → DELIVERED`: only the worker holding the current lease token may complete; set delivered timestamp.
- `PROCESSING → PENDING`: only the lease owner may schedule retry; set bounded error metadata and next-attempt time.
- `PROCESSING → DEAD`: only the lease owner or an explicit recovery operation may mark terminal failure after the configured retry policy.
- Expired `PROCESSING` leases are recoverable through a dedicated routine; stale lease tokens cannot complete or reschedule a newer claim.
- `DELIVERED` and `DEAD` are terminal unless an explicitly audited owner recovery operation is designed later.

Event ID is the consumer idempotency key. Delivery is at-least-once; downstream consumers must be idempotent. The worker cannot change event ID, event type, aggregate, schema version, payload, or Audit rows.

### 6.3 Schema implications

The current Outbox model lacks an explicit lease owner/token/expiry contract. Any schema addition must be designed and tested in a disposable PostgreSQL database before a migration is proposed. This document does not authorize that migration.

## 7. Locking and transaction invariants

- All verifier operations use the current Django connection and outer transaction.
- No verifier routine commits independently.
- Grant/revoke retain Scope → Assignment lock order.
- Scope creation uses the same authority-selection and lock protocol; unique constraints serialize competing creators.
- Publication/lifecycle retain identity/revision/dependency locks before role-assignment authorization locks.
- Outbox claim uses a separate worker-owned lock protocol and must not lock domain identities or role assignments.
- Assignment/Audit/Outbox and domain state changes remain all-or-nothing.

Any lock-order change requires a concurrency review against every existing caller, not only the new verifier function.

## 7.1 Category hierarchy and transfer concurrency

The identity-based leaf predicate requires a serialization rule for hierarchy writers; merely locking the target Category during transfer is insufficient if a concurrent child CategoryRevision can be created without touching that parent identity.

- Every operation that creates or changes a CategoryRevision parent edge must lock both the child Category identity and the Category identity referenced by the exact parent revision, in ascending stable primary-key order, before committing the edge. The exact parent revision remains the immutable historical pin; the parent Category identity is the concurrency serialization point.
- The child-revision creation service, any future draft-parent replacement service, and PostgreSQL trigger must follow this rule. Direct ORM/SQL paths must not bypass it. The database trigger also rejects a cycle in the revision-pinned parent chain.
- Transfer submission may perform an optimistic leaf check, but transfer commit must lock the source and target Category identities in ascending stable primary-key order, then lock Product, then the transfer aggregate/decision and exact authority Assignment rows. It must re-read Product's source and re-evaluate target leaf eligibility while holding those locks.
- ProductRevision creation retains its existing BrandRevision → Product identity order and does not lock Category identity rows; it must validate the supplied CategoryRevision against the authoritative Product category once that identity-level field exists. It must not acquire a Category identity lock after Product.
- Publication retains revision-before-identity locking. Its order is: group/request/member revision rows → affected child/parent Category identities in ascending stable PK order → any relationship endpoint revision rows → Product/Model/Variant identity rows → permission assignments and writes. Category locks are acquired before dependency validation can lock Product-family identities, including groups containing ProductRelationshipRevision. Transfer must not lock CategoryRevision rows that a publication group may already hold; Category identity locks serialize current-pointer changes and parent-edge creation. If implementation needs additional revision-row locks, a complete cross-path deadlock proof is mandatory before coding.
- Parent-edge creation locks the child and parent Category identities in the same stable order; the PostgreSQL trigger repeats the lock for direct SQL writes. Publication locks revision rows first and then the same identity set in stable order. This makes child creation/publication serialize against transfer's target-identity lock and prevents a phantom current child from appearing between leaf validation and commit.
- The lock protocol must be enforced by both Django services and PostgreSQL, and tested with two independent connections for child-edge creation vs transfer, Category publication vs transfer, ProductRevision creation vs transfer, and two concurrent transfers of the same Product.

## 8. Acceptance tests

- Scope: valid GLOBAL/CATEGORY/ENTITY authorization resolution; Runtime GLOBAL creation denied; malformed shapes, missing targets, wrong-category targets, draft-only identity category resolution, category-changing revision cases, duplicate concurrent creation, expired/replayed envelope, and unauthorized actor rejected.
- Bootstrap: active superuser accepted once; inactive/non-superuser rejected; existing admin and concurrent bootstrap rejected; ordinary Runtime cannot execute bootstrap or directly write Scope/Assignment/Audit/Outbox.
- Actor: USER and SYSTEM snapshots validated; missing/inactive actor rejected; FK nullification preserves snapshot; attempted snapshot update/delete rejected; idempotent replay compares actor snapshot.
- Outbox: concurrent claims do not duplicate active leases; stale lease token cannot complete; retry count monotonic; terminal states immutable; worker cannot alter payload/aggregate; Runtime cannot execute worker transitions.
- Atomicity: force failure after Scope, Assignment, Audit, or Outbox write and prove all changes roll back.
- All tests use independent PostgreSQL connections and the actual least-privilege Runtime, owner/migrator, and worker logins.

## 9. Open implementation details

The following remain implementation details to specify before migrations: exact actor snapshot field types/names and constraints; bootstrap credential provisioning; worker lease duration, retry/backoff limits and dead-letter operations; exact function signatures/error codes; and deployment/monitoring controls. These do not reopen the approved policy choices in this document.

## 10. Non-authorization

This is an architecture contract only. It authorizes no application code, migrations, database roles/grants, credentials, keys, deployment, production execution, merge, or PR readiness change.


### 3.4 Product Category transfer — protected operation contract

**Target leaf eligibility (normative, identity-based):**

- A Category target is eligible only if its own `current_published_revision_id` resolves to a `PUBLISHED` CategoryRevision whose `category_id` equals that target identity. Never substitute the highest-numbered revision or infer a pointer.
- Determine children from each *other Category identity's current published revision*, not from every historical CategoryRevision. A current child exists when that current revision's `parent_revision.category_id` equals the target Category identity. Compare the parent Category identity, not the exact parent revision ID: a valid child may intentionally pin an older immutable revision of the same parent identity.
- If any current published child points to the target identity, the target is not a leaf and transfer submission/commit must fail.
- Fail closed if the hierarchy's current state cannot be proven: any Category identity with a non-NULL current pointer that points to another identity or to a non-PUBLISHED revision, or any identity with published revisions but a NULL current pointer, blocks leaf-eligibility decisions until the malformed state is resolved. Draft-only identities with no published revisions do not participate as current children.
- Re-evaluate this predicate under the transfer commit transaction after locking the relevant Category identity/revision rows. Submission-time eligibility is not a durable guarantee; a child may be published before transfer commit.
- The same predicate must be implemented in Django and independently in PostgreSQL. A mismatch, missing row, or concurrent hierarchy change is a rejection, not a best-effort leaf result.


The ordinary transfer workflow requires two independent, side-specific approvals:

- SOURCE approval: an active `CATALOG_ADMIN` assignment on the exact `CATEGORY` scope for the Product's snapshotted source Category, with `catalog.permission_manage`.
- TARGET approval: an active `CATALOG_ADMIN` assignment on the exact `CATEGORY` scope for the target Category, with `catalog.permission_manage`.
- The two approvals must be made by distinct users. The submitter may approve neither side.
- A GLOBAL assignment is not a substitute for either category-side approval and cannot satisfy both sides. Any emergency/global override must be a separate explicitly governed operation, not a fallback in this workflow.

The transfer aggregate is separate from `CatalogReviewRequest`. It records Product, immutable source/target Category identities, submitter, reason, status, idempotency/public operation ID, and append-only side decisions. Product category assignment history is also append-only and records initial assignment/backfill and each committed transfer.

Submission:
1. Authenticate an active actor and read Product's current `category_id` optimistically (without locking); never accept the source Category from caller input.
2. Lock the source and target Category identities in ascending stable primary-key order, then lock Product. Re-read Product.category and reject/retry if the source changed since the optimistic read.
3. Authorize Product editing in the now-verified source category and validate that target is different, published, and an eligible leaf while the Category locks are held.
4. Persist immutable source/target snapshot and append Audit/Outbox submission events atomically.

Decision:
1. Read the transfer request's immutable source/target IDs optimistically, then lock those Category identities in ascending stable primary-key order, lock Product, and only then lock/re-read the transfer request, decision rows, and exact authority Assignment rows.
2. Re-read Product.category and reject stale source snapshots.
3. Require exact CATEGORY-scoped CATALOG_ADMIN authority for the decision side; bind the exact assignment and scope IDs.
4. Enforce side correctness, reviewer distinctness, submitter separation, one decision per side, and append-only decision history.
5. A rejection terminates the request. One approval alone does not change Product.category.

Commit:
1. Read the immutable source/target IDs from the request optimistically, lock those Category identities in ascending stable primary-key order, then lock Product and the transfer request; revalidate source category, target leaf eligibility, both reviewer identities, and exact authority assignments (including active status and permission bundle).
2. Atomically update `Product.category_id`, append one ProductCategoryAssignment history row, and append matching Audit and Outbox events with one stable event ID.
3. A stale request is rejected/expired and cannot overwrite a later transfer. Repeated apply is idempotent.
4. No CatalogScope, role assignment, or other identity is cloned, cascaded, revoked, or rewritten as a side effect.

The global lock order for transfer is therefore Category identities (sorted) → Product identity → transfer aggregate/request/decision → exact authority Assignment rows. Publication follows member revision rows → Category identities (sorted) → dependent endpoint revision rows → Product-family identities → permission assignments. ProductRevision creation retains BrandRevision → Product identity and must not acquire Category locks after Product. The optimistic reads above do not confer authority; every value is re-read after the required locks.

Signed envelope must bind exact canonical bytes for operation/version, actor, Product, source and target Category IDs, transfer request ID, decision side, reviewer, authority assignment/scope IDs, event ID, nonce, issued/expiry times, and key ID. PostgreSQL independently validates all state and authority evidence and records replay protection. Do not trust caller-settable GUCs or HMAC as proof of private-key separation.

The verifier uses the same Django connection and transaction. The Product row is the serialization point for ProductRevision creation and category transfer. ProductRevision creation retains BrandRevision → Product identity and requires the supplied CategoryRevision to belong to `Product.category_id`; it must not acquire Category locks after Product. Transfer obtains source/target Category identity locks first (stable order), then Product, and only then request/authority rows. Both paths therefore serialize on Product without reversing the Category → Product order used by publication and transfer.

Acceptance tests include exact source/target authority, global-admin denial as substitute, distinct reviewer enforcement, requester self-approval denial, revoked authority, stale source, invalid/non-leaf target, concurrent transfer and revision creation, replay/expiry, direct SQL bypass, rollback, and exactly-one history/Audit/Outbox effect.


## Implementation authorization update — 2026-11-21

The user has now authorized implementation on `architecture/reconciliation-v3.2`. The requirements in this contract remain the security acceptance criteria, not merely proposals. The first Product identity-category slice is implemented in migration `0036_product_identity_category_authority`; Category transfer remains blocked until the separate two-sided authority workflow and signed PostgreSQL write verifier are implemented and proven. No production key, credential, database, or deployment operation is authorized by this branch-level implementation approval.
