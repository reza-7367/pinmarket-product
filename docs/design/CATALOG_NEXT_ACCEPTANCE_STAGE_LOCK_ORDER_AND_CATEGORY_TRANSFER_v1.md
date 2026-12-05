# Catalog C8.1 / C8.2 Next Acceptance Stage — Lock Graph, Runtime Boundary, Category Transfer

**Repository:** `reza-7367/pinmarket-product`  
**Branch:** `feature/f1-provisioning-installer`  
**Status:** C8.1 OPEN / BLOCKING; C8.2 is sequenced after C8.1 and C8.3 prerequisites  
**Checkpoint:** 2026-12-05  
**Authority:** `CATALOG_MASTER_ROADMAP.md` and the approved protected-write / Category Transfer contracts.

> This is a stage-specific execution note. The root `CATALOG_MASTER_ROADMAP.md` remains the canonical stage order. This note does not create a new product decision or authorize production roles/grants, credentials, key provisioning, D4, deployment, or feature-flag changes.

## 1. Correct stage order

The active stage is **C8.1 — Global lock graph and effective Runtime privilege boundary**. Do not implement Category Transfer services or verifier DDL yet.

The approved sequence is:

1. **C8.1:** close the global lock-order and implicit-wait graph; define direct-DML dispositions and the effective Runtime/verifier/migrator privilege matrix.
2. Freeze the actual-schema verifier, signer/Actor-binding and provisioning contract under the approved database-only SQL-compromise threat model.
3. **C8.3 prerequisites:** implement and prove generic signed event operation 1, signed CATEGORY/ENTITY Scope operations 4/5, and owner/migrator-only bootstrap against actual Django Catalog tables. Keep Outbox delivery disabled.
4. **C8.2:** only then integrate Category Transfer SUBMIT/DECIDE/REJECT/STALE/APPLY through the fixed verifier. No ORM fallback and no second Audit/Outbox append.
5. Complete focused adversarial PostgreSQL acceptance, then one coherent Catalog/Measurement regression for the completed implementation batch.

This ordering follows the current root roadmap. The earlier draft of this note that placed Category Transfer immediately after lock-order closure is superseded by this C8.1 → verifier/Scope/bootstrap → C8.2 sequence.

## 2. C8.1 current evidence — what exists

### 2.1 Source and migration inventory

- `docs/design/CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md` records a source audit of Catalog and Measurement migration trigger families, including explicit row locks, deferred constraints, FK edges, partial unique indexes and trigger-induced waits.
- The static inventory includes the trigger-sensitive families listed in §§23–24 and the initial/deferred-constraint pass in §25.
- The plan's PostgreSQL catalog snapshot records 209 FKs across public, 171 owned by Catalog/Measurement; all 171 were DEFERRABLE INITIALLY DEFERRED. It also records 134 unique/primary B-tree indexes (45 partial) and 123 non-internal triggers in that tested disposable schema.
- These counts are a historical PostgreSQL 18 disposable-schema snapshot, not a claim about a currently deployed database.

### 2.2 Existing actual-schema inventory harness

`devtools/postgres_privilege_proof/inspect_actual_schema.sql` is a read-only inventory. It reports:
- session/effective identity, role attributes and memberships;
- database/schema/table/column/sequence/function ACLs and ownership;
- foreign-key actions, deferrability and validation;
- constraints, unique/exclusion indexes and triggers;
- SECURITY DEFINER state, owners and function settings;
- default privileges.

`devtools/postgres_privilege_proof/run.sh` creates an isolated PostgreSQL 18/PostGIS disposable database, applies the real Django migrations through the migrator assuming the non-login owner role, creates disposable Runtime/Verifier roles, installs a proof verifier, and runs the inventory in Runtime, Migrator, Owner and Verifier contexts.

This is valuable **actual-migrated-schema inventory evidence**. It is not evidence of the effective grants of any existing development, Staging, or Production database login. The roles and credentials are created inside the disposable test environment.

### 2.3 Existing disposable privilege proof — exact boundary

The current `verify.py` asserts:
- Runtime cannot assume Owner/Migrator/Verifier, create in the public schema, read the proof-private key store, or execute anything except the fixed proof routine.
- Runtime has SELECT-only access to the six governance tables: Scope, RoleAssignment, AuditEvent, OutboxEvent, Permission and RolePermission.
- Runtime direct DML is denied for those six tables.
- Additional trigger-sensitive direct DML checks cover ProductCategoryAssignment and GTINCurrentAssignment.
- A candidate read-only Runtime cannot execute existing Django `SELECT ... FOR UPDATE` paths on Category, Product, Scope, ReviewRequest, MeasurementUnit and MeasurementUnitRevision because PostgreSQL requires UPDATE privilege for the tested row-lock operation.
- Signed grant/revoke, a domain event, replay rejection and selected Audit/Outbox atomicity are tested in the disposable proof model.

`verify_orm.py` specifically tests Assignment bulk-create and QuerySet.update denial. The current proof does **not** establish a final deployable Runtime permission model for all ordinary Catalog workflows.

### 2.4 Lock helper and trigger experiments

The disposable `run.sh` also contains experiments that:
- temporarily grant a narrow UPDATE column privilege and expose a SECURITY DEFINER row-lock helper for Assignment, then remove the grant/function;
- demonstrate the real migrated Product initial-assignment trigger is SECURITY INVOKER and fails closed without its needed history write capability;
- temporarily install a dedicated NOLOGIN SECURITY DEFINER history writer for an isolated experiment, then remove it and restore Runtime Product INSERT denial.

These are proof experiments, not an approved production lock API, trigger ownership model, or Runtime grant template.

### 2.5 Service-level evidence already recorded

The root roadmap records that the service-level Assignment lock-order correction batch passed the historical PostgreSQL Catalog/Measurement regression at tested commit `e13121e4353d8421f94d1bb30bd0d0e75d4e4773` (run 45010691417). Reuse this evidence. Do not repeat the service-level Assignment batch merely to reconfirm it.

The root roadmap also records synthetic Category Transfer PostgreSQL operations 2/3/6/7/8 as passed in run 44979444345. This does not prove real Django-schema Runtime integration or provide the missing Category Transfer Django services.

## 3. C8.1 gaps still open

### 3.1 No final Runtime grant model

The disposable candidate Runtime is effectively read-only for the protected tables and cannot use existing Django row-lock paths that require `SELECT FOR UPDATE`. Granting UPDATE merely to make ORM row locks work would create a write capability unless a separately reviewed narrow-column/API design proves otherwise.

The architecture must define, per table and function:
- whether Runtime may SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER;
- whether row locks are acquired through a fixed SECURITY DEFINER lock coordinator or another approved narrow mechanism;
- how normal application writes remain possible without broad direct DML;
- which writes are verifier-only, owner/migrator-only, worker-only, or normal service writes;
- exact sequence USAGE/SELECT/UPDATE and function EXECUTE permissions;
- role membership, SET ROLE, ownership, PUBLIC/default ACL and schema CREATE rules.

Do not apply blanket REVOKE or broad grants speculatively. Either can break normal service behavior or reopen the direct-write boundary.

### 3.2 Trigger-sensitive table coverage is incomplete

The plan's §§23–24 inventory identifies direct-write/trigger-sensitive families including:
- Product/Model/Variant scalar attribute values and AttributeValueChoice;
- CategoryAttribute and CategoryAttributeChoice;
- CategoryRevision parent edges;
- CatalogMediaUsage and MediaAsset/Derivative paths;
- GTINChangeRequest / GTINCurrentAssignment;
- ProductCategoryAssignment and ProductCategoryTransfer/Decision;
- Product/Model/Variant and revision lifecycle tables;
- CatalogReviewDecision;
- Measurement pins and MeasurementUnit identity/revision;
- the six protected governance tables.

The current executable direct-DML assertions do not exercise every one of these tables. Only the six governance tables plus ProductCategoryAssignment and GTINCurrentAssignment have explicit direct-DML assertions in the inspected `verify.py` path. The actual intended Runtime disposition for each remaining table is not yet demonstrated by this proof.

### 3.3 PostgreSQL implicit wait graph is not closed

The inventory identifies partial unique-index conflict families for AttributeValueChoice, CatalogMediaUsage, CatalogReviewRequest, CatalogRoleAssignment, CatalogScope, GTINChangeRequest, ProductCategoryAssignment/ProductCategoryTransfer, and MeasurementUnit.

The remaining schedule matrix must cover, or rigorously exclude:
- concurrent attach/replace of attribute choices;
- media attach/remove/reorder/primary races;
- review-request create/decision races;
- grant/revoke and duplicate active assignment races;
- concurrent CATEGORY/ENTITY Scope creation and Scope creation vs grant/revoke;
- GTIN request/approval/reassignment conflicts;
- initial Product Category assignment vs open transfer creation/finalization;
- MeasurementDimension base-unit designation races;
- deferred-FK commit/rollback waits across relevant parent/child writes;
- Category hierarchy publication/parent-edge creation vs transfer;
- transfer vs ProductRevision creation and two concurrent transfers for one Product.

A passing service-level lock test or a migration catalog inventory alone does not close these unique-index and deferred-FK wait edges.

### 3.4 Existing branch and workflow evidence must be checked, not guessed

The current lock-order plan contains historical intermediate statuses (for example, an older run marked in progress) that are superseded by later roadmap entries. The root roadmap is the current checkpoint for the completed service-level batch. Before scheduling any test, identify the exact commit and completed workflow result that already covers it. Do not rerun a successful schedule or a whole suite just because an older paragraph says pending.

## 4. C8.1 completion checklist

| Gate | Required closure evidence |
|---|---|
| C8.1-A — source lock graph | Current branch whole-tree lock inventory, including every `select_for_update`, joined-row lock target, explicit trigger lock, FK/deferred/unique-index wait and sequence effect |
| C8.1-B — schedule matrix | Existing passing two-connection tests mapped to each conflict family; only missing schedules added and run on PostgreSQL |
| C8.1-C — Runtime table matrix | Every Catalog/Measurement table and sequence mapped to exact Runtime/Verifier/Owner/Migrator privileges and ownership |
| C8.1-D — direct-write assertions | Actual migrated schema Runtime tests for all protected and trigger-sensitive table DML/DDL surfaces, not just synthetic governance tables |
| C8.1-E — normal workflow compatibility | Required normal Catalog services still work under the final Runtime permission model; no broad UPDATE grant merely to satisfy ORM row locks |
| C8.1-F — function boundary | Exact verifier/lock-coordinator EXECUTE allowlist, non-login owner separation, fixed safe search_path, no PUBLIC execution, no role escalation |
| C8.1-G — evidence | PostgreSQL version, tested commit, exact schedule/test names, result and skipped tests recorded in this plan, status ledger and root roadmap |

## 5. C8.2 Category Transfer — explicitly downstream

The following foundations already exist:
- authoritative Product.category identity;
- append-only ProductCategoryAssignment history;
- ProductCategoryTransfer and ProductCategoryTransferDecision models and database guards;
- exact source/target approval and leaf-validation test coverage;
- event registry entries for submitted, approved, rejected and committed events;
- semantic Audit/Outbox validation against persisted transfer/decision/history rows;
- sorted Category endpoint lock and target-leaf validation helpers.

The following remain open:
- complete Django SUBMIT / DECIDE / REJECT / STALE / APPLY services;
- signed PostgreSQL transfer operation and typed Django adapter;
- real-schema state/authority re-evaluation, replay, idempotency and atomic rollback;
- actual Runtime direct-DML denial for transfer and assignment-history tables;
- focused adversarial PostgreSQL acceptance for transfer-vs-publication, parent-edge creation, ProductRevision creation, grant/revoke, stale requests and duplicate transfers.

**Do not start these C8.2 writes until C8.1 and the C8.3 verifier/Scope/bootstrap prerequisites are closed.** No ORM fallback and no second Audit/Outbox append are permitted.

## 6. Immediate next action

Continue C8.1 with a read-only reconciliation of the current source and proof harness. The next implementation/design artifact should be an explicit **per-table Runtime privilege disposition matrix** paired with the missing lock/schedule matrix. In particular:

1. Map every table/sequence/function in `inspect_actual_schema.sql` to the intended Runtime/Verifier/Owner/Migrator capabilities.
2. Separate true protected-write tables from ordinary domain tables that require normal service writes.
3. Resolve how Django row-lock operations will work without broad Runtime UPDATE privileges; treat the disposable lock-function experiment as evidence, not as the final design.
4. Add direct-DML denial assertions for each table whose final disposition is deny, plus positive normal-service workflow tests for each permitted write class.
5. Add only the missing PostgreSQL independent-connection schedules for partial unique indexes and deferred-FK/trigger waits.
6. Obtain independent review of the resulting matrix before any production role/grant or verifier DDL change.

No application code, SQL migration, database, role/grant, key/secret, deployment, D4 or Feature Flag change is authorized by this note. Keep `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.

## 7. Source documents

- `CATALOG_MASTER_ROADMAP.md` — canonical project order and current checkpoint.
- `docs/design/CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md` — detailed lock protocol and historical correction evidence.
- `docs/reports/CATALOG_PROTECTED_WRITE_PATH_AUDIT_v2.md` — protected tables, Runtime boundary and acceptance matrix.
- `docs/design/CATALOG_GOVERNANCE_PROTECTED_OPERATION_CONTRACT_v1.md` — operation and Category Transfer invariants.
- `docs/design/CATALOG_SCOPE_CREATE_OPERATION_V1.md` — signed Scope-create operations 4/5 and lock constraints.
- `docs/design/CATALOG_SIGNED_EVENT_REGISTRY_v1.md` — closed event families.
- `docs/status/CATALOG_IMPLEMENTATION_STATUS.md` — current implementation/test ledger.
- `docs/decisions/CATALOG_COMMERCE_DECISION_REGISTER.md` — binding decisions and supersession.
