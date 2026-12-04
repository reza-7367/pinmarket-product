# PinMarket — Signed CATEGORY / ENTITY Scope-create Operation v1

**Status:** Proposed typed operation contract; not implementation authorization  
**Branch:** `architecture/reconciliation-v3.2`  
**Date:** 2026-11-22  
**Authority:** `POSTGRES_PRIVILEGED_WRITE_BOUNDARY_DECISION_v2.md` and `CATALOG_GOVERNANCE_PROTECTED_OPERATION_CONTRACT_v1.md`

## 1. Purpose and boundary

Define the exact signed command contract for verifier operations 4 and 5:

- Operation 4: `CATEGORY_SCOPE_CREATE` (wire operation code 4).
- Operation 5: `ENTITY_SCOPE_CREATE` (wire operation code 5).

These operations create only non-GLOBAL `CatalogScope` rows. GLOBAL Scope and first-admin bootstrap remain owner/migrator-only and are not reachable through either Runtime operation.

The ordinary Runtime database identity receives no direct INSERT/UPDATE/DELETE on `catalog_catalogscope`. It may invoke only the fixed signed-command verifier API after the real-schema implementation, grants, and actual Runtime-login tests are reviewed. ContextVars and transaction-local GUCs are not authorization boundaries.

This document freezes a proposed wire meaning and database contract. It does not implement codec, signer, SQL, migration, adapter, role/grant, or runtime configuration.

## 2. Common envelope mapping

Use the existing v1 binary envelope codec without adding parallel unsigned arguments to the verifier:

| Envelope field | Exact meaning for operations 4 and 5 |
|---|---|
| `operation` | Exactly `CATEGORY_SCOPE_CREATE` (4) or `ENTITY_SCOPE_CREATE` (5) |
| `actor_type` | Exactly `USER`; SYSTEM is forbidden |
| `actor_id` | Persisted internal User PK of the authenticated Django Actor |
| `target` | Required exact identity pair `(target_type, target_id)`; never absent |
| `scope_type` | Requested new Scope type: exactly CATEGORY for op 4, exactly ENTITY for op 5 |
| `scope_id` | **The selected authorizing Assignment's Scope ID**, not the new Scope ID |
| `payload_schema_version` | Exactly 1 for this payload schema |
| `command_id` | Non-zero UUID; also used as the Audit/Outbox event ID for a newly created Scope |
| `nonce` | Unique non-zero 16-byte replay nonce |
| `issued_at_us / expires_at_us` | Signed Unix microseconds; verifier checks database time and the existing maximum five-minute lifetime |
| `key_id` | Active, permitted Ed25519 signing key ID |

The detached Ed25519 signature covers the complete encoded envelope. The verifier accepts only envelope bytes and signature bytes. It must parse, verify the exact bytes, then derive every value used for authorization and mutation from that verified representation.

The meaning of `scope_id` is intentionally not the row ID being created. The new Scope ID is database-generated and returned only in the durable command outcome. This prevents a caller from supplying a fabricated future Scope ID or two competing Scope references.

## 3. Target allowlists and shape

### Operation 4 — CATEGORY Scope

- `scope_type = CATEGORY`.
- `target = (CATEGORY, category_id)`.
- The target must resolve to one persisted `catalog_category` identity.
- All other target types, absent target, USER actor, GLOBAL/ENTITY requested scope, and malformed IDs are rejected.

### Operation 5 — ENTITY Scope

- `scope_type = ENTITY`.
- Exactly one persisted target identity from this closed allowlist is accepted:

| Wire target type | Django identity |
|---|---|
| CATEGORY | `Category` |
| PRODUCT | `Product` |
| PRODUCT_MODEL | `ProductModel` |
| PRODUCT_VARIANT | `ProductVariant` |
| ATTRIBUTE_DEFINITION | `AttributeDefinition` |
| ATTRIBUTE_CHOICE | `AttributeChoice` |
| BRAND | `Brand` |
| VARIANT_PACKAGE | `VariantPackage` |
| PRODUCT_RELATIONSHIP | `ProductRelationship` |

USER is present in the general envelope target registry for other operation classes but is explicitly forbidden for Scope creation. Revision rows are not valid targets: scopes bind stable identity rows, not mutable revision IDs. Unknown/future model types require an explicit versioned registry change.

The existing Django target-field mapping is the compatibility baseline: Category, Product, ProductModel, ProductVariant, AttributeDefinition, AttributeChoice, Brand, VariantPackage, ProductRelationship. ProductRelationship remains an exact ENTITY target and does not inherit a Product Category.

## 4. Operation payload schema v1

The operation-specific payload is a fixed binary structure, not JSON and not an open-ended dictionary:

`!Q16sH` followed by exactly `reason_length` UTF-8 bytes.

| Field | Encoding / validation |
|---|---|
| `authority_assignment_id` | unsigned 64-bit positive value compatible with PostgreSQL bigint |
| `correlation_id` | 16-byte non-zero UUID |
| `reason_length` | unsigned 16-bit integer; 1..512 |
| `reason` | exact UTF-8 bytes; valid Unicode, NFC-normalized, trimmed, non-empty, no NUL; max 512 bytes |

No payload field duplicates the envelope's Actor, operation, target, requested Scope type, command ID, nonce, key ID, timestamps, or authority Scope ID. The selected authority Scope ID is the envelope `scope_id`; its selected Assignment ID is the payload field.

The reason is a governance explanation, not an authorization claim. For compatibility with the current `get_or_create_catalog_scope()` service, v1 must sign the existing fixed reason `Catalog authorization scope created`; this contract does not introduce a new user-supplied reason field or silently change the current UI/API. A future caller-supplied reason requires an explicit service/API decision and event schema review. PostgreSQL independently validates byte length, UTF-8 validity, normalization policy as supported by the chosen implementation, and NUL/empty constraints.

## 5. Authority selection and database re-evaluation

The signer may sign only after the trusted Django governance service has authenticated an active Actor, resolved and re-read the target, selected the narrowest qualifying active authority, and acquired the required locks.

PostgreSQL independently re-reads and verifies:

1. Actor exists and is active.
2. Target exists in the exact allowlisted identity table and is still the same target represented in the signed envelope.
3. Selected Assignment exists, belongs to the signed Actor, is active, and references the signed authority Scope ID.
4. Authority Scope is immutable, valid, and covers the target under the exact precedence below.
5. `CatalogPermission(code='catalog.permission_manage')` and `CatalogRolePermission` currently grant that permission to the selected Assignment's role.
6. Requested operation and target shape match exactly; GLOBAL creation is impossible through this API.

Deterministic precedence, matching the current `_catalog_scope_authority()` service:

- CATEGORY target Scope: matching CATEGORY authority, then GLOBAL.
- ENTITY target Scope: exact ENTITY authority, then matching CATEGORY authority if the target has a resolved Category, then GLOBAL.
- No Category is inferred for AttributeDefinition, AttributeChoice, Brand, or ProductRelationship; these require exact ENTITY or GLOBAL authority.
- ProductModel and ProductVariant resolve Category through their owning Product identity. VariantPackage resolves through VariantPackage → ProductVariant → Product. Product resolves from its identity-level `Product.category_id`; a ProductRevision's historical category pin is not authority.
- Category as an ENTITY target is distinct from a CATEGORY Scope for that same Category identity.

The submitted authority Assignment and Scope must be the deterministic winner. The verifier must not silently substitute a different Assignment after signature verification. If current state changes and the submitted authority is no longer the correct active authority, reject and require the Django service to re-authorize and issue a new command.

The permission and role-permission registries are migration/owner-managed and immutable to Runtime. Their current rows still must be read during verification; do not treat an earlier Django check as sufficient.

## 6. Lock order and concurrency

The existing Category Transfer workflow documents the prefix `Category → Product → transfer aggregate → authority Assignment`. Scope creation must not introduce an inverse lock order.

Proposed lock order for Scope creation:

1. Resolve target identity type from the closed map; never trust an arbitrary model label or table name.
2. For a Category target (both CATEGORY and ENTITY), lock that Category identity.
3. For Product-family targets, first read the parent chain only to discover candidate IDs, then lock in the existing global prefix: Category → Product → ProductModel (when present) → ProductVariant (when present) → VariantPackage (when applicable). Re-read every parent FK and the Product identity's current `category_id` after acquiring locks. If the Category or parent chain differs from the discovery read, abort the transaction and retry from the beginning; do not acquire a newly discovered lower-order Category lock after already holding Product/child locks. This handles a concurrent Category Transfer without reversing its Category-before-Product order.
4. For AttributeDefinition, AttributeChoice, and Brand, lock the exact target identity row. For ProductRelationship, lock only the relationship identity; it has no implicit Product Category authority.
5. Lock an existing matching Scope row if it exists.
6. Lock the selected authority Assignment row after the target/Scope locks. Re-read its active state and permission eligibility while holding the lock.
7. Insert the Scope if absent; let the unique target constraint arbitrate concurrent creators.
8. Append Audit and Outbox only for the transaction that actually inserted a new Scope.

The exact SQL lock modes and any additional parent-row locks must be validated against the complete current lifecycle/publication/category-transfer lock map before DDL. Do not weaken Category Transfer's Category-before-Product ordering.

Two concurrent commands for the same target may use different valid authorities. The unique Scope constraint permits exactly one row. The winner creates one Scope and one Audit/Outbox pair. The loser re-reads the existing Scope after the uniqueness conflict, revalidates its own signed Actor/authority against current state, and records an `EXISTING` durable command outcome without a second Scope-created event. If the loser is no longer authorized, it must fail closed. No duplicate Scope or duplicate event is permitted.

## 7. Idempotency and durable outcome

- `command_id` is the command idempotency key and, when a new Scope is created, the corresponding Audit/Outbox `event_id`.
- An exact retry of a consumed command returns the original durable outcome and performs no additional writes.
- Reuse of a command ID with different envelope bytes/signature is rejected as a conflicting command.
- A distinct valid command for an already-existing Scope returns an `EXISTING` outcome with that Scope ID, but creates no new Audit/Outbox event.
- A newly inserted Scope returns `CREATED` with the generated Scope ID.
- The outcome, replay/nonce reservation, Scope mutation, Audit row, and Outbox row are committed in one transaction. Forced failure at any point rolls back all of them.
- The outcome must distinguish CREATED from EXISTING and include the durable Scope ID. A generic success boolean is insufficient.

Whether deterministic authorization failures are retained as terminal command outcomes or rolled back with nonce reservation must match the existing verifier's documented failure semantics; do not invent a second replay policy in operations 4/5.

## 8. Audit and Outbox contract

For CREATED only, append exactly one closed-registry event:

- action: `CATALOG_SCOPE_CREATED`
- event type: **`catalog.governance.scope_created.v2` (proposed)**, because the current v1 registry has an exact two-key payload and cannot safely be extended in place
- aggregate: the newly persisted CatalogScope identity
- event ID: `command_id`
- Actor: the exact USER Actor in the signed envelope, with immutable Actor snapshot once that schema is implemented
- exact v2 payload keys: `scope_id`, `scope_type`, `authority_assignment_id`, `authority_scope_id`, `authority_role`
- in the Audit/Outbox payload, `scope_id` is the newly created Scope row ID; `authority_scope_id` is the signed envelope's common `scope_id`. They are intentionally distinct.
- reason: the exact signed compatibility reason `Catalog authorization scope created`
- authority evidence: PostgreSQL derives `authority_role` from the locked Assignment row; it must not trust a caller-supplied role claim.
- compatibility: do not mutate the meaning or payload of `catalog.governance.scope_created.v1`; register and test v2 as a separate closed event spec and explicitly assess existing consumers before rollout.

Audit and Outbox must be written by the verifier in the same transaction as Scope creation. Runtime must not directly INSERT either table. The verifier must use the exact closed event registry; no caller-selected event labels, aggregate table names, or arbitrary JSON append.

EXISTING outcomes do not emit a second `CATALOG_SCOPE_CREATED` event because no creation occurred.

## 9. Acceptance tests

### Codec and parser
- Python and PostgreSQL agree on golden vectors for both operation codes, every target type, maximum reason, NFC Unicode, and boundary IDs/timestamps.
- Reject absent target, USER target, wrong target for operation 4, unknown target for operation 5, wrong scope type, GLOBAL scope, SYSTEM Actor, zero IDs/UUIDs/nonces, malformed UTF-8, non-NFC text, NUL, empty/oversized reason, wrong payload schema version, truncated/trailing bytes, unknown operation/key, and altered signature.
- Signature mutation tests change each common envelope and payload field independently.

### Authorization and stale state
- CATEGORY authority: exact matching CATEGORY succeeds; GLOBAL fallback succeeds; unrelated CATEGORY and ENTITY fail.
- ENTITY authority: exact ENTITY succeeds for an existing Scope lookup; matching CATEGORY succeeds only for target classes with resolved Category; GLOBAL fallback succeeds; unrelated Category and wrong ENTITY fail.
- Inactive/missing Actor, target, Assignment, Scope, Permission, or RolePermission fail closed.
- Wrong Actor/authority ownership, inactive/revoked Assignment, stale target/category association, forged authority Scope ID, mismatched Assignment/Scope, unsupported target class, and operation/target mismatch are rejected.
- Revocation racing Scope creation serializes and yields either a valid creation before revocation or a rejection after revocation; never an unauthorized create.
- ProductModel/ProductVariant/VariantPackage category resolution is checked against the owning Product identity, not revision pins.

### Concurrency, replay, and atomicity
- Same command retry returns the same outcome without duplicate rows.
- Conflicting command ID is rejected.
- Two different commands concurrently creating the same Scope yield one Scope, at most one creation event, and correct CREATED/EXISTING outcomes.
- Revoke-vs-create and Category Transfer-vs-ENTITY Scope create races run on independent PostgreSQL connections.
- Forced failure after Scope insert, Audit insert, Outbox insert, and outcome persistence leaves no partial state or consumed replay state inconsistent with the documented failure policy.
- Actual least-privilege Runtime login cannot direct-DML any protected table, bypass with GUC/ContextVar, read verifier keys, invoke internal helpers, or create GLOBAL Scope.
- All tests run against the actual Catalog schema and actual Runtime login; synthetic proof tables alone do not satisfy acceptance.

## 10. Implementation gates

This contract is not permission to implement production changes. Before implementation:
1. Reconcile the proposed lock prefix with the complete category transfer, publication, lifecycle, and grant/revoke lock graph.
2. Confirm whether command ID may be the event ID under the actual replay/outcome schema; if not, add a distinct event UUID to this versioned payload contract.
3. Finalize immutable Actor snapshot fields and exact event provenance payload without violating the closed event registry.
4. Implement isolated codec/parser golden vectors, then disposable real-schema PostgreSQL DDL and actual Runtime-login tests.
5. Only after independent review, separately authorize Django signer/adapter and migration rollout. Production role/grant/credential rollout remains a separate explicit approval.

No application code, migration, SQL DDL, role/grant, credential, signing key, database, merge, or deployment is changed by this document.


## 6.1 Complete service lock-graph audit — 2026-11-22

**Result: NOT CLEAR. Do not implement operations 4/5 DDL or verifier dispatch yet.** The source audit covered every file in `catalog/services/` and the principal authorization, revision, relationship, package, review, publication, lifecycle, media, and Category Transfer paths. It found concrete lock-order inversions; the proposed Scope-create order is not yet a safe global order.

### Observed lock sequences

| Service path | Observed order (only material row-lock classes shown) | Source evidence |
|---|---|---|
| Product lifecycle chain | Product → ProductModel → ProductVariant | `lifecycle.lock_identity_set()` |
| Category hierarchy revision | Category identities sorted by PK → CatalogRoleAssignment → new CategoryRevision | `revisions.create_category_revision()` |
| Product / Model / Variant revision creation | Product-family identity chain (where used) → CatalogRoleAssignment; some paths additionally lock existing revision rows | `revisions.py` |
| Publication-group creation | ReviewRequest → (Category identities for Category members) → relationship endpoint revisions → Product-family identities → CatalogRoleAssignment | `publication.create_catalog_publication_group()` and `_validate_dependencies()` |
| Publication-group execution | Group → Members → ReviewRequests → member revisions → Category identities → dependent revisions/identities → CatalogRoleAssignment | `publication.publish_catalog_publication_group()` |
| Revision review decision | ReviewRequest → CatalogRoleAssignment | `review.decide_catalog_review()` for revision targets |
| Identity lifecycle review | Product-family identity chain → ReviewRequest → CatalogRoleAssignment | `review.decide_catalog_review()` for identity targets and `submit_catalog_identity_lifecycle()` |
| Media attach | owner revision → CatalogRoleAssignment → MediaAsset → MediaDerivative | `media.add_catalog_media_usage()` |
| CategoryAttribute creation | CategoryRevision → CatalogRoleAssignment → AttributeDefinition identity | `revisions.create_category_attribute()` |
| Relationship revision creation | CatalogRoleAssignment → endpoint revisions → Product-family identities → ProductRelationship identity (when editing an existing relationship) | `relationships.create_product_relationship_revision()` |
| VariantPackage creation | CatalogRoleAssignment → Product-family identity chain | `variant_packages.create_variant_package()` |
| VariantPackage revision creation | Product-family identity chain → VariantPackage → ProductVariantRevision → CatalogRoleAssignment → PackageType | `variant_packages.create_variant_package_revision()` |
| Category Transfer helper contract | sorted Category endpoints → Product → transfer aggregate → authority Assignment | `category_transfer.lock_category_transfer_endpoints()` docstring; helper itself is read-only and does not implement the workflow |

### Confirmed inversion pairs

1. **Relationship revision vs publication:** relationship creation calls `require_catalog_permission(..., lock=True)` for both endpoint revisions before it locks those revisions and Product-family identities. Publication locks member/endpoint revisions and identities before `_require_permission()` locks assignments. A relationship operation can therefore hold Assignment A while waiting for Revision R, while publication holds R (or its identity) and waits for A. This is a concrete wait-for cycle.
2. **VariantPackage creation vs publication / Scope create:** `create_variant_package()` locks the permission Assignment before `require_effectively_active(..., lock=True)` locks Product → Model → Variant. Publication and the proposed Scope-create path lock the identity chain before the Assignment. If one holds the Assignment and waits for an identity held by the other, the cycle is concrete.
3. **VariantPackage revision vs publication:** package-revision creation locks Product-family identities and the VariantPackage before ProductVariantRevision; publication locks the member revision before dependent identities. The same ProductVariant identity/revision pair can therefore form an identity ↔ revision wait cycle.
4. **CategoryAttribute creation vs AttributeDefinition Scope create:** `create_category_attribute()` locks CategoryRevision, then the edit-draft Assignment, then AttributeDefinition. The proposed AttributeDefinition ENTITY Scope create locks AttributeDefinition before the selected Assignment. Concurrent transactions can form Assignment ↔ AttributeDefinition.
5. **ProductRelationship Scope create vs editing an existing relationship:** the proposed path locks ProductRelationship identity before Assignment, while the existing relationship-edit path locks Assignment before the existing ProductRelationship identity. This is another direct Assignment ↔ Relationship inversion.

### Required correction before implementation

- Do not assume one global total order is already present. Define a versioned lock protocol by shared row classes, then normalize every conflicting service path or explicitly serialize it through a common lock coordinator.
- At minimum, reconcile the five inversion pairs above. The fix must not simply move permission checks earlier: the final authorization decision must still be revalidated while the selected Assignment is locked, after all domain locks that precede it in the agreed protocol.
- For revision/identity conflicts, choose and enforce one order across publication, relationship edits, and VariantPackage revision creation. Do not solve one path by introducing a reverse edge in another.
- Add independent-connection PostgreSQL tests that force each two-transaction schedule (including bounded lock timeout/deadlock detection) and assert one transaction aborts/retries cleanly with no partial Audit/Outbox or domain state.
- Add explicit Scope-create races against relationship editing, VariantPackage creation, CategoryAttribute creation, grant/revoke, and Category Transfer.
- Re-audit database triggers, FK cascades, implicit row locks, and every non-service writer before declaring the graph closed. This pass is source-level evidence, not a PostgreSQL concurrency proof.

The earlier statements in §6 describing the shared Category → Product-family → Scope → Assignment prefix remain the **proposed Scope-create order only**. They must not be read as evidence that the existing application-wide graph already follows that order. Implementation gates remain closed.


## 6.2 Lock-order remediation plan

The source audit and proposed remediation matrix are maintained in [`CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md`](CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md). That plan is design-only. Operations 4/5 remain blocked until the inversion families are corrected, the implicit SQL/trigger/FK lock graph is audited, and the independent-connection PostgreSQL schedules pass.
