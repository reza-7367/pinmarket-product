# PinMarket — Signed Product Creation Operation v1

**Status:** Accepted disposable-proof contract; Django signer/adapter and synthetic PostgreSQL proof implemented; actual-schema migration/integration remains in development; no Production deployment or live DB change  
**Branch:** `architecture/reconciliation-v3.2`  
**Scope:** Creating a Product identity with its required current Category and exactly one INITIAL Category-assignment history row  
**Related:** `POSTGRES_PRIVILEGED_WRITE_BOUNDARY_DECISION_v2.md`, `CATALOG_IDENTITY_CATEGORY_AUTHORITY_DECISION_v1.md`, `CATALOG_MEASUREMENT_RUNTIME_WRITE_MATRIX_v1.md`, `CATALOG_SIGNED_EVENT_REGISTRY_v1.md`

## 1. Executive finding

The current Django service is:

```python
@transaction.atomic
def create_product(*, category_id, actor=None):
    category = Category.objects.select_for_update().get(pk=category_id)
    actor = require_catalog_permission(actor, "catalog.edit_draft", obj=category)
    return Product.objects.create(category=category, created_by=_actor_or_none(actor))
```

The Product insert causes Migration `0038_product_category_assignment_history` to fire an AFTER INSERT trigger. That trigger inserts one `INITIAL` row into `catalog_productcategoryassignment`.

The migration's trigger function is currently ordinary invoker-security PL/pgSQL, not `SECURITY DEFINER`. Therefore it executes with the invoking database identity and needs the relevant INSERT privilege on the history table. The history table's guard also distinguishes trigger-created INITIAL rows from direct INSERTs using `pg_trigger_depth()`.

The disposable P8 proof now grants Runtime temporary INSERT on Product and its sequence, and replaces the trigger function in the disposable database with a SECURITY DEFINER variant. This isolates the history-trigger behavior, but it does **not** prove a least-privilege Product creation boundary. In particular, it does not prove that arbitrary SQL using the Runtime login is unable to create a Product without the Django permission check.

The shared Ed25519 envelope registry now defines `PRODUCT_CREATE` as operation code 9. The Django signer and fixed Product-create adapter are implemented behind `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED` (disabled by default). The disposable PostgreSQL proof has passed signed Product insertion, exact typed replay, Runtime direct-write denial, atomic rollback, and mixed Preflight/direct-consume command/nonce races. The actual Catalog tables, migration-owned roles/grants, and real Runtime integration are still pending.

**Conclusion:** Product creation uses the signed-operation boundary so Runtime does not receive direct Product INSERT. The feature flag remains disabled until the actual-schema migration and Runtime integration pass.

## 2. Proposed operation

Add a new fixed operation literal and versioned operation code:

- Operation: `PRODUCT_CREATE`
- v1 operation code: `9` (registered in the shared proof codec and PostgreSQL parser; golden-vector and PostgreSQL CI coverage passed)
- Actor: `USER`
- Target: `CATEGORY(category_id)` — the Product's Category identity.
- Scope: the **actual authority Scope row** selected for the Actor's `catalog.edit_draft` permission. The narrowest qualifying active Assignment wins: `ENTITY` (exact Category), then `CATEGORY` (exact Category), then `GLOBAL`; Assignment PK breaks ties. The selected Scope ID is not the Category ID; it is the primary key of the `CatalogScope` row. All candidate Assignments are locked in ascending PK order before selection.
- Payload schema version: `1`

The signed envelope's actor ID is the authoritative `Product.created_by_id`. The target Category identity and the authority Scope are distinct signed references: PostgreSQL must verify that the selected active Assignment belongs to the Actor, grants `catalog.edit_draft`, and references exactly the signed authority Scope, and that the Scope is one of the permitted scopes for the target Category. No Product ID is accepted from the caller; PostgreSQL allocates it and returns it as the durable command outcome.

Proposed closed payload v1:

| Field | Type | Rule |
|---|---|---|
| `correlation_id` | UUID | Non-zero UUID; command-level correlation |

The v1 payload is exactly the 16-byte network-order UUID. It carries no free-form reason and no caller-selected entity identifiers. The command UUID remains the idempotency key.

No arbitrary JSON, caller-selected table/column, caller-selected Product ID, caller-selected creator ID, or caller-supplied history ID is accepted.

The command ID is the idempotency key. An exact retry of the same still-valid envelope returns the original Product ID and history row ID. Reusing a command ID with different bytes is rejected. A different command ID creates a distinct Product only if the current authorization and domain predicates still pass.

### 2.1 Durable result must be returned through the fixed API

The original disposable `consume_signed_command(envelope_bytes, signature_bytes)` returned only `command_id`, an opaque `outcome_ref`, and `was_replay`. The shared disposable API has now been extended to return nullable `result_entity_type`, `result_entity_id`, and `result_history_id` fields; existing operations return NULL in those fields, and exact Product-create replay returns the persisted Product/history IDs.

The Product-create integration therefore needs a typed durable result without exposing a second general-purpose Runtime API. Preferred shape: extend the fixed consume API's result with nullable, operation-specific identity fields (for example `result_entity_type`, `result_entity_id`, and `result_history_id`). For non-Product-create operations these fields remain NULL. The replay path must read and return the exact same persisted result. Do not make Django issue a second privileged query against the verifier's internal outcome tables, and do not expose a separate unrestricted result lookup function.

The exact common return-type change must be checked against every existing caller and proof assertion before implementation.

## 3. Preconditions and authorization

The verifier must independently perform the following checks; a valid signature alone is not authorization:

1. The authenticated PostgreSQL session is the ordinary Runtime login and can invoke only the fixed `consume_signed_command(envelope_bytes, signature_bytes)` entry point.
2. The Ed25519 signature verifies over the exact original envelope bytes; key ID is active and not revoked; issued-at/expiry are valid against database time; nonce and command ID are not replayed.
3. Actor is an existing active User and matches the signed actor ID.
4. Target Category exists and its ID equals the signed target ID. The authority Scope is a separate signed reference: its ID must resolve to the exact Scope row used by the selected Assignment. Do not require the authority Scope ID to equal the Category ID; GLOBAL and ENTITY scopes have their own Scope identities.
5. The permission registry is consulted for `catalog.edit_draft`. The verifier locks every candidate Assignment (active and inactive) in ascending PK order, then resolves the narrowest active candidate using the shared precedence: ENTITY(Category) → CATEGORY(Category) → GLOBAL, with PK tie-break. This is the project-wide Catalog delegation rule implemented by `_permission_assignment_rank()` and `require_catalog_permissions()`.
6. The Django locked single-permission helper now delegates to the same candidate-locking and narrowest-scope resolution path. PostgreSQL must mirror it exactly: do not lock only the first active row by PK, do not rank by PK before scope specificity, and do not use a different Scope precedence. Re-evaluate active status after locks are acquired; fail closed if no active qualifying Assignment remains.
7. The Category's eligibility predicate is revalidated under the Category identity lock.

### 3.1 Category eligibility — resolved by D-PRC-001

The approved identity-category decision says Product creation requires an existing, active Category identity. The current Category model has no simple `is_active` Boolean, and the current `create_product()` service does not call `validate_published_leaf_category()`.

The latter helper requires a valid current PUBLISHED CategoryRevision and no currently published child. That predicate is already used for Category Transfer targets, but the source does not establish that Product creation itself must be restricted to published leaves.

The following alternatives were evaluated; the accepted rule is Option C as recorded in D-PRC-001:

- **A. Published leaf only:** require a valid current PUBLISHED revision and no current published child. This aligns Product creation with the existing transfer-target predicate.
- **B. Published Category, including non-leaf:** require a valid current PUBLISHED revision but allow parent categories.
- **C. Existing Category identity only:** allow a draft Category identity, if that is intentionally part of the Catalog authoring workflow.

Do not silently equate “active” with “published leaf”; the current source does not establish that equivalence.

**Accepted decision D-PRC-001: Option C (existing Category identity) for the first signed Product-create increment.** This decision is frozen for v1. The Category identity model has no `is_active` field; `create_category()` deliberately creates the Category identity before any CategoryRevision exists; and the Product Category history test creates a Product immediately after `create_category()`. Requiring a published leaf would change the current Catalog authoring lifecycle and would need a separate policy decision. Under Option C, “active” means that the Category identity row exists and is not otherwise invalidated; PostgreSQL still locks and re-reads that row and validates the signed category-scoped permission. This policy is recorded in `CATALOG_PRODUCT_CREATE_ARCHITECTURE_DECISIONS_v1.md`.

## 4. Lock and transaction protocol

The signed verifier executes inside the caller's existing Django transaction and never commits independently.

Proposed lock order:

0. Generate a fresh `command_id` and 16-byte non-zero `nonce` in the Django adapter before any database lock.
1. Acquire two transaction-scoped advisory locks: one namespaced by `command_id`, one by `nonce`. Acquire their 64-bit keys in ascending numeric order. Both the Preflight coordinator and `consume_signed_command` call the same internal helper; the helper is not executable by Runtime directly.
2. Lock the target Category identity row `FOR UPDATE`.
3. Lock the Actor row `FOR SHARE` and revalidate active status.
4. Lock every candidate Assignment (active and inactive) in ascending PK order, including only scopes that can apply to this Category and roles that grant `catalog.edit_draft`.
5. Resolve the narrowest active candidate: ENTITY(Category) → CATEGORY(Category) → GLOBAL; the lowest Assignment PK breaks equal-rank ties. Bind that Assignment's actual Scope ID/type into the signed authority fields. Keep the target Category ID distinct from the authority Scope ID.
6. Reserve/consume the command ID and nonce under unique constraints in the same transaction. The advisory locks make Preflight-first and direct-consume paths share the same lock order, including different commands racing on one nonce.
7. Insert Product with the signed Category target and Actor; create exactly one `INITIAL` history row through the existing trigger; persist Product ID and history ID as the typed outcome.
8. Commit only with the outer Django transaction.

The Category → Actor → Assignment order remains the accepted DQ-10 Option B domain-lock prefix, preceded by the command/nonce advisory locks. The disposable PostgreSQL proof uses a fixed typed `lock_product_create_authority(actor_id, category_id, command_id, nonce)` SECURITY DEFINER coordinator. It rechecks the same authority inside the signed mutation. The same internal command/nonce-lock helper is used by the coordinator and consume API, and Runtime cannot execute that helper directly.

A failure at any stage—including trigger execution, history insert, command outcome insert, or outer transaction commit—must leave no Product, INITIAL history row, consumed nonce, command reservation, or outcome committed.

## 5. Product and INITIAL history write boundary

The Runtime login must not receive direct INSERT on `catalog_product`, direct sequence access needed to create Products, or direct INSERT on `catalog_productcategoryassignment`.

The verifier-owned SECURITY DEFINER operation is the only Runtime-reachable write path for this operation. It must:

- use a fixed safe `search_path`, schema-qualified object references, no unsafe dynamic SQL, and revoked PUBLIC execution;
- be owned by a non-login verifier principal, not by Runtime;
- receive only the minimum INSERT/sequence privileges required on Product and INITIAL history;
- derive Product category and creator exclusively from verified envelope fields;
- return generated Product/history identities as a durable outcome;
- reject direct Runtime INSERT into Product and direct Runtime INSERT of both INITIAL and TRANSFER history rows;
- leave Product category UPDATE and TRANSFER history to the separate Category Transfer operation.

### 5.1 Trigger implementation choice

The disposable PostgreSQL proof selected the **trigger-mediated** shape: a verifier-owned SECURITY DEFINER Product INITIAL-history trigger creates exactly one row while Runtime has no direct history INSERT privilege. The actual Catalog migration must apply this shape to the existing `public.catalog_product_category_initial_assignment_fn()`, with a fixed safe `search_path`; it must not add a second history-writing path.

The existing history guard remains responsible for enforcing the INITIAL/TRANSFER row shape. The nested INITIAL insert is accepted only through the trigger-depth path. The separate TRANSFER path and its ownership/provenance checks must remain unchanged.

Do not grant Runtime direct history INSERT merely to make the current invoker-security trigger work. Do not use a caller-settable GUC as proof that the INSERT came from the verifier.

The exact `event_id` strategy must be fixed. The current trigger generates it independently with `gen_random_uuid()`; the command outcome can bind the generated history row ID. If the event UUID is instead derived from the signed command ID, the trigger/verifier contract and retry behavior must explicitly enforce that one-to-one mapping.

## 6. Audit and Outbox semantics — v1 decision resolved; future event remains separate

The current `create_product()` service does not call `record_catalog_event()`. The closed `CATALOG_SIGNED_EVENT_REGISTRY_v1.md` does not currently define a `PRODUCT_CREATED` action/event pair. The INITIAL assignment-history row is not itself a Catalog Audit or Outbox event.

The first implementation preserves the current observable behavior. A future Product-created event requires a separate event-registry decision. It must not invent a generic Audit/Outbox payload or silently omit an event that another approved contract requires.

**Accepted decision D-PRC-002: preserve the current no-Audit/no-Outbox behavior for the first Product-create increment.** The existing service does not append either record and the current event registry has no Product-created event. The signed command ledger/outcome plus the immutable INITIAL category-assignment history provide the operation/replay evidence without silently widening the event contract. A future `PRODUCT_CREATED` event can be added only as a separately reviewed registry change with exact payload and consumer semantics.

The selected no-Audit/no-Outbox policy is recorded in D-PRC-002. If a future change emits a Product-created event, define its exact action/event pair, aggregate, payload, before/after state, and rollback semantics, then add it to both the Django event registry and PostgreSQL verifier.

## 7. Required acceptance tests

### Positive PostgreSQL tests

- Valid signed command creates exactly one Product with the signed Category and Actor.
- Exactly one INITIAL assignment row exists and matches Product ID, Category ID, and Actor ID.
- The command outcome returns the generated Product and history IDs.
- Exact retry returns the same outcome and creates no additional rows.
- Product, history, command ledger, nonce ledger, and outcome commit or roll back atomically.
- A real Django `create_product()` adapter succeeds through the same connection and outer transaction under the intended Runtime login.

### Negative/security tests

- Runtime direct INSERT into `catalog_product` is denied.
- Runtime direct INSERT into `catalog_productcategoryassignment` for both INITIAL and TRANSFER is denied.
- Runtime cannot use Product or history sequences directly.
- Missing/forged/tampered/expired/revoked-key/wrong-operation/wrong-actor/wrong-target/wrong-scope/malformed/replayed commands are rejected.
- Actor inactive or missing is rejected.
- Missing, inactive, wrong-scope, or concurrently revoked `catalog.edit_draft` authority is rejected.
- Category missing or ineligible under the finally approved eligibility rule is rejected.
- A command cannot be changed to another Category, Actor, Product ID, or payload while reusing its signature.
- Runtime cannot read public-key registry internals, invoke pgsodium directly, call parser/internal mutation helpers, assume verifier/owner/migrator roles, replace routines/triggers, or perform DDL.
- Failure injection at Product insert, INITIAL history trigger, and outcome persistence leaves no partial state.
- Two independent PostgreSQL sessions racing the same command produce one creation and one exact replay outcome; different commands racing a revoke/Category state change serialize and re-evaluate authorization.

### Django integration tests

- `create_product()` retains its public Python API and returns the created Product instance.
- The service locks Category before permission Assignment and calls the verifier on the same database connection inside `transaction.atomic()`.
- The service does not call `Product.objects.create()` under the Runtime login.
- Verifier failure propagates and rolls back the surrounding transaction.
- Existing Category-scoped authorization tests remain valid, including GLOBAL fallback only where the current permission model allows it.

## 8. Current proof versus required proof

| Evidence | What it establishes | What it does not establish |
|---|---|---|
| P8.0 real-migration baseline | With temporary disposable Product/sequence INSERT grants, the actual Migration 0038 SECURITY INVOKER trigger reaches the history INSERT and fails with `42501` because Runtime lacks history-table INSERT | Successful least-privilege Product creation; signed authorization; production migration change; Django integration |
| P8 disposable SECURITY DEFINER variant | A separately replaced trigger in the disposable DB can create exactly one INITIAL history row while Runtime lacks direct history INSERT; direct Runtime history INSERT remains denied; temporary Product/sequence grants are revoked afterward | The proposed trigger owner/grants are production-ready; signed Product authorization; actual migration trigger changed; Django integration |
| Ed25519 + signed Product-create proof (PostgreSQL CI run #197, commit `bce68b29`) | Exact-byte signature verification; signed Product INSERT; exact typed replay; authorization re-evaluation; one INITIAL history row; Runtime direct-write denial; atomic rollback; mixed Preflight/direct-consume command and shared-nonce races without Deadlock | Actual Catalog tables and Django Runtime integration; production role/grant rollout |
| Category Transfer proof | Signed Category Transfer operations in synthetic tables, including authority, replay, rollback, and concurrency checks | Product creation; actual Catalog schema; Django service integration |
| Catalog/Measurement full regression | Django Catalog/Measurement behavior on the tested PostgreSQL CI database/commit | Effective least-privilege Runtime login or signed Product creation |

## 9. Implementation sequence and current state

1. **Complete:** Category eligibility and Audit/Outbox policy are recorded in `CATALOG_PRODUCT_CREATE_ARCHITECTURE_DECISIONS_v1.md`.
2. **Complete:** Payload v1 is a fixed 16-byte non-zero correlation UUID; operation code 9 is registered.
3. **Complete:** Python and PostgreSQL envelope/payload parsers have matching golden vectors and malformed-input rejection tests.
4. **Complete:** The synthetic PostgreSQL proof uses the fixed signed consume API, typed authority coordinator, and internal command/nonce advisory-lock helper.
5. **Complete:** PostgreSQL CI run #197 proves signed Product creation, exact typed replay, current authority checks, one INITIAL history row, Runtime direct-write denial, rollback atomicity, mixed Preflight/direct-consume races for both duplicate command and shared nonce, and concurrent distinct Product creates.
6. **In progress:** Translate the proven boundary to actual Catalog tables and migrations. The table/column mapping and initial-history trigger contract are now reconciled; the additive migration and real Runtime integration remain.
7. **Complete (application layer):** The Ed25519 signer, fixed Product-create envelope builder, Django adapter, feature flag (disabled by default), and adapter unit tests are implemented. The adapter creates command ID and nonce before Preflight and signs only after current DB authority is returned.
8. **Next:** Add the additive actual-schema migration and disposable PostgreSQL integration using the real Catalog models/tables under `pinmarket_runtime`; then run a fresh full Catalog/Measurement regression on the coherent commit.
9. Production role/grant/credential installation, private-key provisioning, migration application to live databases, deployment, merge, and live-data mutation remain outside this branch-level approval.

**Delegated authority boundary:** The project owner has delegated routine architecture and development-branch implementation approvals to the assistant. This authorizes additive code, migrations-as-code, disposable proofs, and CI changes in the development branch. It does not authorize applying migrations to a live database, changing live roles/grants/credentials/keys, deploying, merging, or mutating production data.


## 10. Actual Catalog schema reconciliation findings

The actual model mapping to use in the migration is:

- Actor: `public.accounts_user` (`is_active`).
- Category target: `public.catalog_category`; Category has no separate `is_active` field, so D-PRC-001's eligibility is existence of the Category identity.
- Scope: `public.catalog_catalogscope`. `GLOBAL` has no Category FK; both `CATEGORY` and Category-targeted `ENTITY` use `category_id`.
- Assignment: `public.catalog_catalogroleassignment` (`user_id`, `role`, `scope_id`, `is_active`, `id`). Lock all candidates in ascending Assignment ID, then select ENTITY → CATEGORY → GLOBAL; PK breaks ties, matching the project-wide Django helper.
- Permission: join `public.catalog_catalogrolepermission` to `public.catalog_catalogpermission` by `permission_id`, and match `code='catalog.edit_draft'`.
- Product: `public.catalog_product`. A raw verifier INSERT must explicitly set `created_at`, `category_id`, `created_by_id`, `lifecycle_status='ACTIVE'`, and NULL lifecycle-change/published-revision fields to match the ORM's initial state.
- Initial history: `public.catalog_productcategoryassignment`. Let the existing Product INSERT trigger create the row; read its generated ID for the durable outcome. Do not insert a second history row from the verifier.

The application principals are the established boundary roles: `pinmarket_owner` (NOLOGIN schema owner), `pinmarket_migrator` (deployment-only migration login), `pinmarket_runtime` (Django DB identity), and `pinmarket_verifier` (NOLOGIN SECURITY DEFINER owner/key reader). The migration must not create or modify these roles on a live database; CI/disposable setup must provision them explicitly. Runtime retains the SELECT needed to retrieve the created Product and EXECUTE only on the two fixed entry points. Runtime receives no direct Product/history INSERT or required sequence privilege.

The actual `catalog_security` schema, public-key registry, replay ledgers, verifier routines, grants, and SECURITY DEFINER trigger alteration are still to be added as development-branch migration code. No migration has been applied to a live or user database. The feature flag remains disabled by default until real-schema Runtime integration passes.
