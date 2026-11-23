# PinMarket — Signed Domain Authorization and Protected Mutation Proof Plan v1

**Status:** Next disposable proof gate; application integration and database migration remain unauthorized  
**Branch:** `architecture/reconciliation-v3.2`  
**Baseline proof:** GitHub Actions run `44930291797`, commit `753592c17938c82d94dbf2e496fee2aeaa203068`  
**Related:** `POSTGRES_PRIVILEGED_WRITE_BOUNDARY_DECISION_v2.md`, `DJANGO_SIGNED_CATALOG_WRITE_CONTRACT_v1.md`, `CATALOG_SIGNED_EVENT_REGISTRY_v1.md`, `CATALOG_GOVERNANCE_PROTECTED_OPERATION_CONTRACT_v1.md`, `ED25519_KEY_LIFECYCLE_REPLAY_PROOF_CONTRACT_v1.md`

## 1. Purpose and boundary

The Ed25519 envelope, key lifecycle, replay ledger, transaction rollback, Runtime privilege boundary, and key-revocation concurrency are now proven in a disposable PostgreSQL 18 CI database.

The next proof must establish that a valid signature is not treated as authorization by itself. PostgreSQL must independently re-read current actor, target, scope, permission, role-assignment, and domain state, then execute only a closed operation with an exact payload schema.

This plan authorizes **disposable proof code and CI fixtures only**. It does not authorize changes to Django application services/models, production roles or grants, migrations, real database data, key provisioning, deployment, merge, or PR readiness.

## 2. Verified baseline

Run `44930291797` on commit `753592c17938c82d94dbf2e496fee2aeaa203068` passed:

- canonical Ed25519 envelope parsing and exact-byte signature verification;
- PENDING/ACTIVE/RETIRING/REVOKED key policy, database-clock validity, immutable key material, and forward-only transitions;
- exact retry, command-ID conflict, global nonce-reuse rejection, and rollback of a failed synthetic operation;
- two-session duplicate-command and duplicate-nonce races;
- both consume-first and revoke-first key-row-lock races;
- Runtime denial of direct verifier/parser/pgsodium access and direct ledger/key-registry access;
- owner-only replay-ledger consistency assertions.

The proof still stores only a **synthetic outcome**. It does not yet authorize a Catalog operation or mutate a Catalog row, Audit row, or Outbox row.

## 3. Source-level gaps to close

The following are current source observations, not production implementation decisions:

1. `codec.py` has a closed numeric operation-name map, but the payload remains opaque bytes. It does not define or validate an operation-specific payload schema.
2. `consume_signed_command()` verifies signature/key/time and replay identity, then writes a synthetic outcome. It does not re-evaluate Catalog actor, target, permission, scope, role assignment, or domain state.
3. `has_catalog_permission()` and `_has_catalog_scope_permission()` implement application-side permission checks. The signed PostgreSQL verifier must independently repeat the relevant checks against current rows.
4. `grant_catalog_role()` currently validates the role, persisted scope, active target user, and `catalog.permission_manage`, then creates the assignment. The inspected source does not yet reject self-grant or bind the exact authorizing Assignment/Scope provenance into the assignment event payload.
5. `revoke_catalog_role()` checks current permission and protects the last active GLOBAL ADMIN. The database verifier must re-read and enforce those facts under a compatible lock order.
6. `record_catalog_event()` currently accepts caller-supplied action, event type, and payload after basic length/entity/revision checks. It does not yet enforce the complete closed event registry or strict event-specific payload schemas. Its actor normalization can turn a missing/unauthenticated actor into a NULL actor rather than rejecting a user-originated event.
7. Current `CatalogAuditEvent` has a nullable live Actor FK but no immutable actor snapshot fields. The approved governance contract requires historical USER/SYSTEM actor provenance independent of later user deletion.
8. Runtime privilege restrictions have been proven only in the isolated proof schema. Actual grants on the migrated Django Catalog tables have not been provisioned or tested.

These gaps must remain explicit until the corresponding proof and later application integration pass.

## 4. Operation registry and fail-closed dispatch

The envelope's current operation codes are:

| Code | Operation | Planned proof order |
|---:|---|---|
| 1 | `AUDIT_OUTBOX_APPEND` | Later, after event schema registry |
| 2 | `ROLE_GRANT` | First domain-authorization proof |
| 3 | `ROLE_REVOKE` | First domain-authorization proof |
| 4 | `CATEGORY_SCOPE_CREATE` | Separate follow-on proof |
| 5 | `ENTITY_SCOPE_CREATE` | Separate follow-on proof |

No generic write-anything operation is permitted. The PostgreSQL dispatcher must route each supported operation to one fixed handler and reject an operation whose handler/schema is not yet implemented. A valid envelope with an unsupported operation must not create a synthetic or domain outcome.

**Target-type registry:** the proof codec now has explicit stable codes for all current `CatalogScope` targets: USER=1, CATEGORY=2, PRODUCT=3, PRODUCT_MODEL=4, PRODUCT_VARIANT=5, ATTRIBUTE_DEFINITION=6, ATTRIBUTE_CHOICE=7, BRAND=8, VARIANT_PACKAGE=9, PRODUCT_RELATIONSHIP=10. Python round-trip/golden coverage passed in CI run `44931423333`. Before production use, freeze these codes in a versioned wire-contract review; do not overload a code or accept free-form Django model labels.

The operation code, payload schema version, actor type, target type/ID, scope type/ID, key ID, command ID, nonce, issued-at, and expires-at are all signed fields.

## 5. First domain proof: role grant and role revoke

The first domain fixture should model the current relational authority facts closely enough to prove the authorization algorithm:

- active/inactive users;
- immutable Catalog Scope identity and exact GLOBAL/CATEGORY/ENTITY target shape;
- versioned Catalog Permission and RolePermission rows;
- append-only Catalog Role Assignment identity and one-way revocation;
- Catalog Audit and Outbox rows linked by one event ID;
- verifier-owned replay command/nonce/outcome rows.

The SQL verifier must independently enforce:

### 5.1 Common actor and target checks

- envelope actor type is USER for these operations;
- actor exists and is active at execution time;
- target exists and is active at execution time;
- actor and target are different for ROLE_GRANT (self-grant is always rejected);
- target Scope exists, is immutable, and has a valid GLOBAL/CATEGORY/ENTITY shape;
- operation, target type, target ID, scope type, and scope ID match the payload and authoritative rows;
- command is currently valid and key is eligible at database time;
- command and nonce are not already consumed except for a matching exact idempotent retry.

### 5.2 Authority selection

The signed payload binds the exact authority Assignment ID and authority Scope ID used by the Django service. PostgreSQL must not trust those values as proof; it independently recomputes the qualifying authority and verifies the bound row is the selected one.

For the currently approved Catalog policy, deterministic precedence is:

1. exact matching ENTITY Scope;
2. matching CATEGORY Scope;
3. GLOBAL Scope.

For a CATEGORY target, only its matching CATEGORY or GLOBAL assignment may qualify. For a GLOBAL target, only GLOBAL may qualify. The selected active Assignment's role must currently grant `catalog.permission_manage` through the owner-managed RolePermission registry.

The Django service and PostgreSQL verifier must use the same precedence and compatible lock order. A mismatch, stale authority Assignment, revoked Assignment, changed permission bundle, or mismatched authority Scope must fail closed.

### 5.3 Delegation and grant invariants

- reject self-grant, including a redundant grant where the actor already has the role;
- target user must be active;
- requested role must be in the closed CatalogRole registry;
- exact target Scope must be within the Grantor's currently authorized Scope;
- delegation must not expand the Grantor's effective authority or scope;
- no duplicate active assignment;
- immutable assignment identity and creation provenance;
- grant event payload must bind grantor, target, granted role, target Scope, created Assignment ID, exact authority Assignment ID, and authority Scope ID;
- no hidden lineage cascade or automatic revocation when the Grantor later loses authority.

### 5.4 Revoke invariants

- bind the exact assignment ID, target user, role, and Scope;
- assignment must exist, match all signed fields, and be active;
- actor must currently hold `catalog.permission_manage` for the exact assignment Scope;
- enforce the last-active-GLOBAL-ADMIN invariant under a serialization lock;
- revocation is one-way and append-only; no reactivation or deletion;
- revoke event payload binds revoker and exact authority Assignment/Scope provenance.

## 6. Operation payload format decision gate

Do not silently treat opaque payload bytes as JSON or accept generic JSON without a canonicalization contract.

Before implementation, choose and version one strict representation. The preferred first proof candidate is a compact typed binary payload with fixed field order, explicit integer widths, bounded UTF-8 reason length, and no optional/duplicate/trailing fields. The envelope already binds the payload bytes exactly.

A first candidate is now implemented in `payloads.py` and `postgres_payload_parser.sql` for ROLE_GRANT and ROLE_REVOKE. The fixed layouts bind the closed role code, authority Assignment/Scope IDs, correlation UUID, and bounded NFC UTF-8 reason. GitHub Actions run `44931423333` on commit `2a4442fdea08445bdae4589cc65906709fcf3756` passed 17 Python tests and independent PostgreSQL parser/golden-vector assertions.

The payload parser must be independently implemented in Python and PostgreSQL and compared against shared golden vectors. It must reject:

- unsupported payload schema version;
- unknown role or scope codes;
- truncated or trailing bytes;
- zero/overflow IDs;
- invalid UTF-8 or overlong reason;
- operation/payload mismatch;
- inconsistent duplicated actor/target/scope fields;
- any field not defined by the exact operation schema.

The binary role payloads are a disposable proof candidate, not yet a production serialization approval. They must be reconciled with the existing JSON Audit/Outbox consumer contract before Django integration. Passing parser parity does not prove authorization or protected mutation.

## 7. Atomic mutation + Audit + Outbox proof

After authorization tests pass, the disposable PostgreSQL handler must perform the actual fixture mutation and both event writes in the same transaction:

- ROLE_GRANT: insert one assignment, one immutable Audit row, one Outbox row;
- ROLE_REVOKE: transition one active assignment to revoked, one immutable Audit row, one Outbox row.

Use the command ID as the stable event/idempotency identity unless the final event contract approves a distinct event ID field. Audit and Outbox must share the exact event ID and correlation semantics.

Test forced failures after each write boundary. In every failure case, assignment state, Audit, Outbox, command reservation, nonce reservation, and outcome must all roll back. Exact retry after a successful commit returns the prior outcome without duplicating any row.

Runtime receives no direct INSERT/UPDATE/DELETE on protected assignment/Audit/Outbox tables and no access to replay or key ledgers. Only the fixed signed operation handlers are executable.

## 8. Required PostgreSQL acceptance matrix

- valid grant and valid revoke;
- inactive actor, inactive target, unknown actor, unknown target;
- self-grant and invalid role;
- wrong target user, wrong scope, wrong scope type, mismatched authority ID/scope;
- exact ENTITY vs CATEGORY vs GLOBAL precedence;
- revoked/stale authority assignment;
- permission removed from RolePermission after signing;
- duplicate active grant, repeated revoke, assignment mismatch;
- last GLOBAL ADMIN revoke and concurrent last-admin revokes;
- same command exact retry, changed payload under same command ID, nonce reused by another command;
- expired, future-issued, revoked-key, and wrong-operation envelopes;
- failure after assignment write, after Audit write, and after Outbox write;
- independent two-session grant/revoke races and authority-revocation races;
- direct Runtime DML denial, GUC spoofing denial, direct ledger/key access denial, function replacement denial;
- exact event ID, event type, schema version, payload, actor, target, and authority provenance consistency.

All tests run only in a fresh disposable PostgreSQL CI instance. No project database, local development database, or production data may be used.

## 9. Later gates — not part of the first role proof

1. CATEGORY/ENTITY Scope creation with target-shape and authorization validation.
2. Closed event registry and signed Audit/Outbox append for media, review, lifecycle, and publication call sites.
3. Immutable Actor USER/SYSTEM snapshots and event-specific payload schema enforcement.
4. Owner/migrator-only GLOBAL Scope and first-admin bootstrap.
5. Worker-only Outbox delivery claim/lease/retry/dead-letter routines.
6. Replay retention and cleanup that cannot reopen a replay window.
7. Django signer/adapter integration on the same connection and outer transaction.
8. Full PostgreSQL application tests under the actual least-privilege Runtime role.
9. Independent security review, backup/restore and rollback rehearsal.

No production migration, grant, key, credential, deployment, merge, or readiness transition is authorized by this plan.
