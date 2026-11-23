# PinMarket — Catalog Protected Write-Path Audit v2

**Status:** Repository-wide static source inventory and architecture reconciliation; no application implementation or database change authorized  
**Branch:** `architecture/reconciliation-v3.2`  
**Reviewed HEAD:** `88c80e429940d6367ead1ac73b3dedc547c823a5`  
**Supersedes:** The *coverage conclusion* of v1 only. The v1 document remains the historical record of the initial findings.  
**Scope:** Protected Catalog Governance/Audit/Outbox tables, Django production writers, management commands, migrations, proof harness, tests/fixtures, and the approved delegation policy.

## 1. Executive conclusion

The Python source inventory found no additional production writer of the six protected governance/audit tables outside the Catalog governance/audit paths described below. Test fixtures and the disposable PostgreSQL proof contain deliberate direct writes and privilege probes; these are not production entry points.

The repository-wide static inventory is now materially more complete than v1, but it is not a substitute for runtime evidence under the final least-privilege PostgreSQL login. CI's disposable proof now asserts Runtime SELECT-only access and direct INSERT/UPDATE/DELETE denial for all six protected tables. Its positive signed-write paths still exercise only Assignment, Audit, and Outbox. The proof uses synthetic grants and a broad proof-only SELECT grant; it does not establish a complete production privilege matrix or real Django integration.

The main architectural blockers are now precise:

1. Role delegation must persist the exact authority assignment used by the grant. The approved policy is independent delegation, with self-grant prohibited and no hidden revocation cascade.
2. The current grant service checks that the actor has `catalog.permission_manage` in the target scope, but does not reject self-grant or persist which active assignment authorized the operation.
3. The SQL proof verifier does not independently re-evaluate `catalog.permission_manage`, delegation scope, or self-grant policy. A valid signature alone is not authorization.
4. CATEGORY/ENTITY Scope creation is a real Runtime domain operation, but has no general signed verifier boundary. GLOBAL Scope creation is bootstrap-only.
5. Audit append remains generic; Actor attribution can become NULL; aggregate/revision and event-specific payload truthfulness are not fully verified.
6. Bootstrap is a separate privileged write path and is not represented in the closed event inventory.
7. No production Outbox delivery writer/dispatcher was found. Delivery must remain disabled until its principal and state-transition contract are specified.

No application code, migration, database, role, grant, credential, signing key, deployment setting, production data, or PR state was changed by this audit.

## 2. Repository-wide writer inventory

### 2.1 Protected tables

| Protected table | Production INSERT path | Production UPDATE path | Production DELETE path | Target boundary |
|---|---|---|---|---|
| `catalog_catalogscope` | `get_or_create_catalog_scope()`; `bootstrap_catalog_admin.py` for GLOBAL | None | None | Signed Scope-create operation for CATEGORY/ENTITY; GLOBAL owner/bootstrap-only; no Runtime direct DML |
| `catalog_catalogroleassignment` | `grant_catalog_role()`; bootstrap command | `revoke_catalog_role()` only | None | Dedicated signed grant/revoke operations; no Runtime direct DML |
| `catalog_catalogauditevent` | `record_catalog_event()` | None | None | Dedicated signed event append; no Runtime direct DML |
| `catalog_catalogoutboxevent` | `record_catalog_event()` | No production dispatcher/service found | None | Signed append; a separate delivery boundary is required before dispatch |
| `catalog_catalogpermission` | Versioned migrations; canonical test-fixture restoration | None | Migration reversal only | Migration/owner-only; Runtime DML denied |
| `catalog_catalogrolepermission` | Versioned migrations; canonical test-fixture restoration | None | Migration reversal only | Migration/owner-only; Runtime DML denied |

### 2.2 Production application paths

- `catalog/services/authorization.py:get_or_create_catalog_scope`: creates CATEGORY/ENTITY scopes after checking `catalog.permission_manage`; rejects GLOBAL creation.
- `catalog/services/authorization.py:grant_catalog_role`: checks role allowlist, persisted scope, active target, and `catalog.permission_manage`; locks Scope before Assignment; creates the Assignment and appends Audit/Outbox in the transaction.
- `catalog/services/authorization.py:revoke_catalog_role`: locks Scope before Assignment; checks `catalog.permission_manage`; prevents removal of the last GLOBAL CATALOG_ADMIN; revokes without deleting history; appends Audit/Outbox in the transaction.
- `catalog/management/commands/bootstrap_catalog_admin.py`: creates/gets GLOBAL Scope and inserts the first global ADMIN assignment for an active Django superuser. This is a distinct bootstrap authority path, not an ordinary grant.
- `catalog/services/audit.py:record_catalog_event`: the single shared Audit+Outbox append helper. Callers are the governance services, media usage services, publication services, and review/lifecycle services.
- No production Outbox delivery/update service was found in the inspected Catalog service modules.
- No production writer of Catalog Permission or RolePermission outside versioned migrations was found.

### 2.3 Non-Catalog application paths

The Python files in Accounts, Cart, Orders, Stores, Measurement, Media Assets, project configuration, and shared utilities were scanned for protected model names, protected table names, the governance write contexts, the event helper, raw SQL, and ORM bulk/update/delete patterns. No additional production writer of the six protected tables was found. Unrelated SQL in Media Assets, Orders, and Measurement targets other tables.

### 2.4 Tests, fixtures, and proof-only writes

- `catalog/test_helpers.py` and Catalog test modules create Scope and Assignment fixtures under explicit test write contexts.
- Governance/Audit tests deliberately attempt direct ORM, bulk, and raw SQL mutations to verify model/trigger denial.
- `devtools/postgres_privilege_proof/prepare_fixtures.py` creates a synthetic GLOBAL Scope in a disposable database.
- `verify.py` and `verify_orm.py` perform direct-DML, GUC-spoof, privilege, signature, replay, and rollback probes against the disposable database.
- These paths are test/proof infrastructure, not production service writers. They must remain isolated from normal Runtime permissions and production credentials.

## 3. Migration and database-guard reconciliation

The migration review confirms the following:

- Migration 0019 creates the Permission, Scope, RolePermission, and RoleAssignment models and seeds the canonical permission/role bundles. The seed mapping gives `catalog.permission_manage` only to `CATALOG_ADMIN`.
- Migration 0020 adds UPDATE/DELETE immutability guards for Scope, Assignment, Permission, and RolePermission. It does not provide a general Scope INSERT authorization guard.
- Migration 0021 adds append-only Audit and guarded Outbox update/delete behavior. Its Audit trigger explicitly permits Actor FK nullification.
- Migration 0024 adds a BEFORE INSERT/UPDATE/DELETE trigger on Scope, but its INSERT branch only validates the special ProductRelationship-scope shape. It does **not** generally authorize or prevent raw INSERT of valid GLOBAL/CATEGORY/ENTITY scopes. Therefore CPW-05 remains open.
- Migration 0031 adds `catalog.media_manage` to the Editor bundle.
- Migration 0033 freezes the Permission and RolePermission registries except for the fixed canonical permission and role-permission INSERT combinations.
- Migration 0034 checks the transaction-local Assignment-write GUC and initial Assignment state. The GUC is caller-settable and is defense-in-depth only; it is not an authorization credential.

The disposable proof now asserts SELECT-only access and direct INSERT/UPDATE/DELETE denial for Scope, Assignment, Audit, Outbox, Permission, and RolePermission. It does not establish the complete Runtime privilege state required by ordinary production workflows. The proof's broad SELECT grant is proof-only and must not become the production grant template.

### 3.1 PublicationGroup context GUC is not an authorization boundary

Migration 0027 uses the transaction-local setting `pinmarket.catalog_publication_group_id` as a selector in the revision-publication and current-pointer guards. The application publication service sets it with `set_config(..., true)` only after it has locked the group, requests, member revisions, Category identities, dependent identities, and authority rows, and after dependency and permission validation.

The database trigger checks that the selected ID names a DRAFT PublicationGroup containing the exact APPROVED PUBLISH review request for the revision. This is useful consistency validation, but the GUC itself is caller-settable; it does not prove that the setting came from the trusted publication service, that the complete service validation sequence ran, or that the associated Audit/Outbox events and PublicationGroup state transition were committed.

The existing negative test in `catalog/test_relationships.py` sets this GUC directly but supplies invalid publication metadata (a NULL publisher). It proves that publication metadata is required; it does **not** prove that a caller cannot spoof the GUC while supplying otherwise valid metadata. No successful adversarial spoof attempt is claimed here, but the trigger's use of a caller-controlled selector must not be represented as independent authorization.

**Production blocker:** until the full signed publication verifier is integrated, an ordinary Runtime database identity must not have direct DML authority to publish revisions, change current-published pointers, or mutate publication/review state. The eventual verifier must validate the exact approved group/member set, actor and current permissions, all dependencies, and the complete state transition, then atomically perform the revision updates, pointer updates, request/group transitions, Audit, and Outbox writes. The verifier's execution capability must not be granted merely because a caller supplied the GUC value.

Required adversarial acceptance test: under the actual least-privilege Runtime login, create an approved DRAFT PublicationGroup, set the GUC to its ID, and attempt direct revision publication plus current-pointer mutation with otherwise valid publication metadata. The attempt must be denied. The positive signed-verifier path must prove that all expected revision, pointer, request, group, Audit, and Outbox changes occur exactly once and roll back together on failure.


## 4. Delegation policy — reconciled with the owner's approved decision

The following policy is approved and is no longer an open architecture question:

1. **Independent delegation:** revoking or losing the Grantor's authority does not automatically revoke assignments previously granted by that Grantor.
2. **No self-grant:** an actor cannot grant any Catalog role to themselves, including a role/scope combination that appears redundant.
3. **No authority expansion:** an actor may delegate only a role within the target scope for which the actor currently has effective `catalog.permission_manage` authority. The target's resulting authority must not exceed the authority the Grantor is exercising for that target scope.
4. **No hidden cascade:** there is no automatic descendant revocation, expiry, or lineage cascade.
5. **Durable provenance:** the grant record and its Audit event must preserve the Grantor, Grantor role, target user, granted role, target Scope, and the exact active authority Assignment and authority Scope that permitted the grant.
6. **Independent enforcement:** Django must enforce the policy before signing; PostgreSQL must independently re-read current Permission, RolePermission, Assignment, actor, target, and Scope state and enforce the same invariants before accepting the signed grant.

### 4.1 Required grant evidence

The current `CatalogRoleAssignment.created_by` field is insufficient. It records who created the row, but not the authority that permitted the delegation.

The grant command/event must bind at least:

- Grantor user ID;
- Grantor role;
- Grantor authority Assignment ID;
- Grantor authority Scope ID and Scope type/target;
- target user ID;
- granted role;
- granted target Scope ID and Scope type/target;
- immutable Assignment ID created by this grant;
- policy/envelope version and event/correlation identity.

Use deterministic authority selection: choose the narrowest qualifying active `CATALOG_ADMIN` assignment for the target (exact ENTITY before matching CATEGORY before GLOBAL). The current uniqueness constraint permits at most one active assignment for a given user/role/scope, so this precedence yields one authority row. Django and PostgreSQL must apply the same rule under the same lock order. If the role-permission model later permits multiple roles to hold `catalog.permission_manage`, this selection rule must be versioned before that policy change.

The current implementation does not enforce no-self-grant and does not persist the exact authorizing Assignment/Scope. These are concrete implementation gaps, not merely documentation gaps.

## 5. Event, Actor, and aggregate contract gaps

### 5.1 Closed event registry

`record_catalog_event()` still accepts free-form action/event-type strings and caller payloads. It does not enforce a closed action/event pair registry or event-specific payload schema. The helper also accepts arbitrary persisted-looking entity instances when no revision is supplied.

The final registry must enumerate all current production event families, including:

- governance: Scope created, role granted, role revoked;
- bootstrap: first global Catalog administrator bootstrapped;
- media: usage added and removed;
- publication: group created, each revision published, group published;
- review: revision submitted, review started, approve/reject, withdrawn;
- lifecycle: Product/ProductModel/ProductVariant retire/recover submission and completion.

Each entry must bind exact action, event type, aggregate type, optional revision type, payload schema, required/optional keys, and semantic cross-checks. Scope and PublicationGroup are explicit aggregate types; they must not be admitted through a generic `catalog.*` label rule.

### 5.2 Actor immutability

`record_catalog_event()` normalizes missing or unauthenticated Actor to `None`. The Audit model allows NULL Actor, and the FK uses `SET_NULL`; migration 0021 explicitly allows this nullification. User deletion can therefore erase the direct Actor reference from historical audit rows.

User-originated events must require an authenticated, active Actor. Any system event must use an explicit, allowlisted system-principal representation. Persist immutable Actor identity independently of the live User FK (at minimum actor type and stable user ID snapshot); a live FK may remain only as a navigational reference and must not be the historical source of truth.

### 5.3 Aggregate/revision truthfulness

Before signing and again in PostgreSQL, resolve the aggregate and optional revision through closed model/table registries. Re-read them in the active transaction, verify existence and exact ownership, and validate event-specific state transitions and related rows. The verifier must not trust positive IDs, arbitrary model labels, or caller-provided JSON as proof that the domain operation occurred.

Audit and Outbox must continue to share one event ID and commit/rollback with the originating domain operation.

## 6. Scope creation, bootstrap, and privilege matrix

### 6.1 Scope creation

Runtime must support ordinary CATEGORY/ENTITY Scope creation because the current domain service creates these during application operation. It must do so through a dedicated signed Scope-create verifier operation. GLOBAL Scope creation remains one-time bootstrap-only.

The Scope verifier must validate the allowed shape, target existence, uniqueness, actor activity, exact `catalog.permission_manage` authority, no self-grant relevance, and replay/idempotency. Runtime direct INSERT/UPDATE/DELETE on Scope remains denied.

### 6.2 Entity Scope category-resolution edge case

The current `_catalog_object_scope()` derives Product, ProductModel, ProductVariant, and VariantPackage category scope from their `current_published_revision` chain. For an identity with no current published revision (for example, a newly created draft-only identity), the resolver returns `category_id=None`.

Consequently, a CATEGORY-scoped ADMIN cannot currently create an ENTITY Scope for that draft-only identity through `get_or_create_catalog_scope()`; the authorization check sees only an exact ENTITY or GLOBAL authority. This is a concrete source-level behavior. Whether it is intended is not documented.

Before freezing the Scope verifier, decide what the authoritative category of an identity-level Scope is when no published revision exists, or when revisions can change category: published revision only, a specific submitted/draft revision, a stable identity-level category binding, or no category inheritance until publication. Do not silently infer from the latest draft without a lifecycle rule. Django and PostgreSQL must share the selected resolver and tests must cover draft-only and category-changing revision cases.

### 6.3 Bootstrap

Bootstrap is a separate owner/migrator-only one-time operation, not a general Runtime capability. It must have explicit preconditions, serialization, a dedicated audit event in the closed registry, and a documented owner-controlled credential path. It must not be implemented by granting ordinary Runtime unrestricted Scope/Assignment INSERT privileges.

### 6.4 Target privilege matrix

| Table | Runtime SELECT | Runtime direct INSERT/UPDATE/DELETE | Verifier routine | Migration/owner | Delivery worker |
|---|---|---|---|---|---|
| Scope | As required by authorization/domain reads | Denied | Dedicated signed CATEGORY/ENTITY create only | Full DDL; GLOBAL bootstrap | None |
| RoleAssignment | Required for authorization checks | Denied | Signed grant/revoke only | DDL | None |
| AuditEvent | As required by authorized audit reads | Denied | Signed append only | DDL | None |
| OutboxEvent | As required by authorized diagnostics/dispatch reads | Denied | Signed append only | DDL | Narrow delivery transition only |
| Permission | Required for authorization reads | Denied | Read-only verifier access | Versioned changes only | None |
| RolePermission | Required for authorization reads | Denied | Read-only verifier access | Versioned changes only | None |

The final grant script must enumerate exact table/sequence/function privileges and be tested as the actual Runtime login. No schema-wide broad SELECT shortcut is acceptable in production.

## 7. Signer and verifier boundary

The current threat model is arbitrary SQL execution under the ordinary Runtime database identity; full compromise of the Django process/host is explicitly outside the selected boundary unless the threat model is later expanded.

Within that model:

- Signing authority and key material must be outside PostgreSQL and unavailable through SQL/session state, GUCs, database settings, logs, or user-controlled payloads.
- The signer must be a narrow typed internal interface callable only after the relevant domain service has authenticated, authorized, validated, and acquired locks. It must not be a generic signing oracle.
- SQL-injection-controlled query construction must not provide a route to request arbitrary signatures.
- Separate envelope schemas and verifier routines are required for domain event append, Scope creation, role grant, and role revoke. Bootstrap is a separate owner/migrator operation.
- PostgreSQL must independently re-evaluate database-verifiable authorization invariants; signature validity only authenticates the exact command bytes.
- The verifier runs in the caller's current Django transaction and connection. No autonomous transaction, independent commit, or asynchronous Governance hand-off is allowed.
- Canonical serialization, strict types, duplicate-key rejection, key IDs, expiry, nonce/replay retention, rotation, revocation, and incident response must be finalized before implementation.

Process isolation of the signer from the entire Django process is not implied by the current threat model. What is mandatory now is isolation from the SQL execution/database trust path and proof that arbitrary SQL cannot obtain signatures for arbitrary commands. A future threat-model expansion to full application-process compromise would require a separately authenticated signer service or equivalent isolation.

## 8. Outbox delivery boundary

No production dispatcher/update service was found. Do not enable delivery as part of the signed append integration.

Before dispatch is implemented, define a separate worker identity or equivalent narrowly scoped routine. It may update only delivery metadata and state; it must not alter event identity, payload, aggregate, or Audit data. Specify an explicit transition graph, claim/lease ownership, retry/backoff, monotonic attempt count, terminal-state handling, idempotent consumer behavior, and concurrency/worker-crash recovery. Runtime's append capability must not imply delivery-update authority.

## 9. Required acceptance matrix

The Django/PostgreSQL integration stage must include, at minimum:

- Direct Runtime DML/DDL denial for all six protected tables, including bulk ORM, raw SQL, TRUNCATE, role escalation, Assignment GUC spoofing, and PublicationGroup GUC spoofing with otherwise valid publication metadata.
- Runtime EXECUTE limited to the exact signed routines; verifier key access denied.
- Positive/negative Scope creation across GLOBAL/CATEGORY/ENTITY and target types.
- Grant/revoke tests for every role and scope shape; inactive actors/targets; wrong-scope authority; scope expansion; self-grant; duplicate grant; repeated revoke; reactivation; last-GLOBAL-ADMIN protection.
- Audit assertions for exact Grantor, Grantor role, authority Assignment/Scope, target, granted role/Scope, and created Assignment ID.
- Independent delegation test: revoke the Grantor's assignment after a successful grant; the delegate assignment remains active and no cascade is emitted.
- No hidden lineage cascade under concurrent grant/revoke.
- Event registry positive/negative tests for unknown action/event pairs, unknown keys, wrong aggregate, nonexistent aggregate, mismatched revision owner, wrong state transition, malformed payload, and event-ID reuse with changed content.
- Actor missing/inactive/system-principal tests and user-deletion/Actor-snapshot retention tests.
- Bootstrap one-time/parallel-attempt tests under owner/migrator, with no ordinary Runtime capability.
- Outbox append atomicity plus worker-only transition, invalid-transition, lease, retry, terminal-state, and concurrency tests.
- Forced failure after each protected write proves domain mutation + Assignment/Audit/Outbox changes roll back together.
- Concurrent same-grant, grant/revoke, permission-revocation-vs-grant, Scope-create race, publication, and lifecycle tests under independent PostgreSQL connections using the documented lock order.
- Full application tests under the actual least-privilege Runtime login.

## 10. Related event contract

The exact current action/event/aggregate/payload inventory is maintained in `CATALOG_SIGNED_EVENT_REGISTRY_v1.md`. Scope creation, bootstrap, Actor snapshot, and Outbox worker operation contracts are specified in `CATALOG_GOVERNANCE_PROTECTED_OPERATION_CONTRACT_v1.md`. That registry is a design baseline and still requires the acceptance tests in its final section; it does not imply the registry is implemented or that the verifier currently enforces it.

## 11. Remaining work sequence

1. Update the Django Signed-Write Contract and PostgreSQL boundary decision to reflect the approved delegation policy and this completed source inventory.
2. Freeze the event/action/aggregate/payload registry, including bootstrap and Scope/PublicationGroup aggregate semantics.
3. Finalize Actor snapshot and retention semantics.
4. Freeze Scope-create and bootstrap contracts and the six-table privilege matrix.
5. Specify the delegation evidence fields and deterministic authorizing-assignment selection rule.
6. Specify Outbox worker ownership and state transitions.
7. Freeze canonical envelope, signer boundary, key lifecycle, replay/expiry, and verifier operation schemas.
8. Build the Django/PostgreSQL test matrix and disposable proof extensions.
9. Only then begin reviewed implementation work; migrations, database role/grant changes, credentials, key provisioning, deployment, and merge remain separately gated.

**Verification status:** static source/document inspection only. No local Django tests, PostgreSQL tests, CI workflow, migration, or runtime privilege proof was executed as part of this audit. No code or database changes were made.


## 12. Cryptographic proof limitation discovered in follow-up

The disposable proof's HMAC key is shared by the Python signer and PostgreSQL verifier and is stored in the verifier-owned database table. This proves Runtime cannot read the tested shared secret; it does not prove the signing secret is absent from PostgreSQL.

The preferred candidate is asymmetric Ed25519 verification, with the private key held outside PostgreSQL and only public verification keys stored in the database. See `CATALOG_SIGNED_WRITE_CRYPTOGRAPHIC_DESIGN_REVIEW_v1.md`. This candidate still requires a pinned extension compatibility/security proof before it can become the implementation contract.


### CategoryRevision ownership immutability

A pinned CategoryRevision must never be reassigned to another Category identity, including while DRAFT. Reassigning category_id after a ProductRevision pins it would silently rewrite the semantic owner of historical evidence and create an ungoverned category move outside the dedicated transfer operation.

The implementation boundary is extended with:
- Django clean() and save() checks rejecting owner changes for every existing CategoryRevision.
- The PostgreSQL BEFORE UPDATE OF category_id trigger already installed by migration 0002 rejects direct SQL and QuerySet bulk updates; source inspection confirmed this existing guard, so no duplicate migration is needed.
- Model-save, QuerySet.update, and raw-SQL rejection tests assert that the stored owner remains unchanged.

This invariant does not implement Category transfer. No new migration was added and no local or production migration has run.


## Implementation update — 2026-11-22

The protected-write audit's earlier delegation gap has been partially closed in the application layer:

- `grant_catalog_role()` already rejects self-grant and now records the selected authority Assignment/Scope and Grantor role in the event payload.
- `revoke_catalog_role()` now records the selected authority Assignment/Scope and revoker role in the event payload.
- `record_catalog_event()` now uses a closed registry and requires an active authenticated Actor.

These changes do not close the PostgreSQL verifier boundary. The database must still independently re-read current authority state, enforce delegation invariants, validate aggregate/revision truthfulness, and perform protected mutation plus Audit/Outbox atomically under the signed verifier. Current model/trigger guards are defense-in-depth only: because the legacy custom GUC is caller-settable, they do not establish effective Runtime direct-DML denial. That denial is demonstrated only by the synthetic grants in the disposable proof, not by an existing development/production Runtime login.


## CI evidence update — six protected-table direct-DML denial (2026-11-22)

GitHub Actions run **45015795917** passed on commit `e22eb74b2dc28b95c1e28a4cecc0f94efa2ef770`. In the disposable PostgreSQL 18 database, Runtime's effective SELECT-only privilege state was asserted for all six protected tables: Scope, RoleAssignment, AuditEvent, OutboxEvent, Permission, and RolePermission. Direct INSERT, UPDATE, and DELETE attempts against Scope, Permission, and RolePermission were independently rejected with SQLSTATE `42501`; existing direct-denial checks for Assignment, Audit, and Outbox also passed. The complete signed-write, replay, atomicity, GUC-spoofing, and migration/runtime separation proof passed.

This closes the **synthetic six-table direct-DML assertion gap only**. It does not establish grants on an existing database, prove ordinary domain workflow compatibility under the final Runtime grants, or implement the signed Scope-create, publication, and Outbox-delivery APIs. Actual Runtime role evidence and all broader acceptance gates remain open.



## Reconciliation correction — identity-level Product category and Scope target locking (2026-11-22)

This addendum supersedes the source-behavior statement in §6.2 that category authorization for Product-family identities is derived from the current published revision chain.

The approved `CATALOG_IDENTITY_CATEGORY_AUTHORITY_DECISION_v1.md` has since been implemented in the current branch:

- `Product.category` is a required, protected FK and the authoritative current category for the Product identity.
- `_catalog_object_scope()` resolves Product directly through `Product.category_id`; ProductModel, ProductVariant, and VariantPackage resolve through their owning Product identity. Draft-only identities therefore have a category scope before their first publication.
- `catalog/test_service_authorization.py` covers `test_product_identity_category_is_authoritative_before_first_publication` and `test_product_family_draft_identities_inherit_product_category_scope`.
- Ordinary ProductRevision creation cannot reclassify the Product. The Product category changes only through the separate governed Category Transfer boundary.

Accordingly, the draft-only identity category-resolution question in §6.2 is **RESOLVED IN CURRENT SOURCE**. It must not be carried forward as an open design decision. The Category Transfer workflow itself remains unavailable: `catalog/services/category_transfer.py` currently exposes endpoint-locking and leaf-validation helpers only; the Django SUBMIT/DECIDE/APPLY services and the signed PostgreSQL operation remain unimplemented/blocked.

The Django Scope creation service is also implemented, not merely a proposed contract. Current `get_or_create_catalog_scope()` locks and re-reads the target identity chain before Scope and authority rows. For Product-family targets it acquires Category identity before Product → Model → Variant → VariantPackage as applicable, then Scope, then the selected authority Assignment. The final source also revalidates the discovered parent/category chain after locking. The latest tests exercise Category-before-Product ordering and Product ENTITY Scope creation.

GitHub Actions run **45018713062** passed on commit `8c6023cd178fae7de26c01d85020d635d19665f9`; Django system checks, migration dry-run, and the full Catalog/Measurement PostgreSQL regression passed. The separate targeted-test step was skipped and is not claimed as an independent pass.

**Boundary remains unchanged:** this is the Django ORM/service implementation and lock-order evidence only. Scope creation still writes Scope and Audit/Outbox through the current ORM path; it is not integrated with the signed verifier. Runtime direct DML on protected tables remains denied in the target architecture, and Scope-create verifier operations 4/5 remain blocked until the typed signed API and actual-schema Runtime tests are approved and implemented. No migration, database role/grant, credential, verifier DDL, production data, merge, or deployment was changed by this correction.
