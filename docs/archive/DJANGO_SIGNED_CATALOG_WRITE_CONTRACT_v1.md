# Django Signed Catalog Write Contract and Integration Test Plan v1

**Status:** design artifact for review; not implementation authorization  
**Branch:** `architecture/reconciliation-v3.2`  
**Scope:** Django service integration contract for signed PostgreSQL writes to Catalog audit/outbox and Catalog role assignments  
**Non-goals:** no executable changes, no migration, no database provisioning, no production grants, no secret/key creation, no merge or PR readiness change

## 1. Executive decision

The current Django services already own domain validation, authorization, and transaction boundaries. The signed-write adapter must preserve those semantics rather than becoming a second, weaker authorization layer.

The integration is acceptable only when all of the following hold:

1. A domain service completes its existing validation and obtains its existing permission checks while holding the locks required by its domain protocol.
2. The signed envelope is produced by a trusted signer that is not reachable through arbitrary SQL or user-controlled payload construction.
3. The PostgreSQL verifier validates the envelope, actor/target state, exact operation kind, scope, replay identity, and operation-specific invariants. It must not treat a valid HMAC as authorization by itself.
4. The verifier performs the privileged insert/update in the caller's current transaction. It must not commit independently.
5. Domain state, audit row, outbox row, or role-assignment mutation either all commit or all roll back.
6. The current Django service APIs remain the only application entry points. Direct ORM/raw SQL writes to protected tables remain denied to Runtime.

A Python wrapper around the existing `record_catalog_event()` is not sufficient: it must not merely sign arbitrary caller-supplied labels and payloads. Likewise, moving the current role-assignment INSERT behind a SQL function without reproducing its authorization and invariants is not sufficient.

## 2. Current code facts inspected

### 2.1 Existing transaction and authorization boundaries

- `record_catalog_event()` is `transaction.atomic`; it validates a persisted entity, action/event-type lengths, revision class/owner compatibility, and idempotent reuse of `event_id`. It appends one `CatalogAuditEvent` and one `CatalogOutboxEvent`.
- The audit and outbox rows share `event_id`; the outbox payload includes the audit row ID, event type, schema version, action, aggregate identity, optional revision identity, correlation ID, and caller data.
- `has_catalog_permission(user, permission_code, obj=..., lock=True)` is deny-by-default and locks matching active role-assignment rows. Object scope can resolve to GLOBAL, CATEGORY, or exact ENTITY. Unknown object types fail closed.
- `_has_catalog_scope_permission(actor, target_scope, lock=True)` checks `catalog.permission_manage` against GLOBAL, matching CATEGORY, or matching ENTITY scope.
- `grant_catalog_role()` locks the scope then the active target assignment; validates the role, persisted scope, active target user, and `permission_manage`; creates an immutable-history assignment; and emits a governance audit/outbox event.
- `revoke_catalog_role()` locks the scope before the assignment, checks `permission_manage`, prevents revoking the last active GLOBAL ADMIN, records revocation metadata, and emits an audit/outbox event.
- `get_or_create_catalog_scope()` does not allow application-created GLOBAL scope. It checks `permission_manage` before creating CATEGORY/ENTITY scope and emits a scope-created event.
- `CatalogScope` is immutable and non-deletable. `CatalogRoleAssignment` preserves historical rows; its user/role/scope/creator/creation time are immutable and revoked rows cannot be reactivated. Model-level guards and a PostgreSQL trigger supplement service checks.
- `CatalogAuditEvent` is append-only and non-deletable. `CatalogOutboxEvent` is append-only at creation; delivery lifecycle updates are owned by the delivery service.

### 2.2 Existing audit/outbox call-site inventory

The following production service call sites were inspected:

| Service entry point | Audit action / event type | Authorization already performed by caller |
|---|---|---|
| `get_or_create_catalog_scope` | `CATALOG_SCOPE_CREATED` / `catalog.governance.scope_created.v1` | `catalog.permission_manage` in the new/existing target scope |
| `grant_catalog_role` | `CATALOG_ROLE_GRANTED` / `catalog.governance.role_granted.v1` | `catalog.permission_manage` in target scope; target user active |
| `revoke_catalog_role` | `CATALOG_ROLE_REVOKED` / `catalog.governance.role_revoked.v1` | `catalog.permission_manage` in assignment scope; last GLOBAL ADMIN guard |
| `add_catalog_media_usage` | `CATALOG_MEDIA_USAGE_ADDED` / `catalog.media.usage_added.v1` | `catalog.media_manage` on exact draft revision; media asset rights/readiness/derivative ownership checks |
| `remove_catalog_media_usage` | `CATALOG_MEDIA_USAGE_REMOVED` / `catalog.media.usage_removed.v1` | `catalog.media_manage` on exact draft revision; published usage immutable |
| `create_catalog_publication_group` | `PUBLICATION_GROUP_CREATED` / `catalog.publication_group.created.v1` | `catalog.publish` checked for every exact member revision after dependency validation |
| `publish_catalog_publication_group` | one `REVISION_PUBLISHED` / `catalog.revision.published.v1` per revision, then `PUBLICATION_GROUP_PUBLISHED` / `catalog.publication_group.published.v1` | group/request/revision state, dependency checks, and `catalog.publish` checked for every exact member revision |
| `submit_catalog_revision` | `REVISION_SUBMITTED` / `catalog.revision.submitted.v1` | `catalog.submit_review` or `catalog.merge_request` on exact revision |
| `start_catalog_review` | `REVIEW_STARTED` / `catalog.review.started.v1` | `catalog.review` on the target |
| `decide_catalog_review` | `REVIEW_APPROVE` or `REVIEW_REJECT` / `catalog.review.approve.v1` or `catalog.review.reject.v1` | reviewer distinct from submitter/creator; `catalog.review` and `catalog.approve` on target; approval-count/state checks |
| approved identity lifecycle in `decide_catalog_review` | `PRODUCT_RETIRED/RECOVERED`, `PRODUCT_MODEL_RETIRED/RECOVERED`, or `PRODUCT_VARIANT_RETIRED/RECOVERED`; event `catalog.product[._model|._variant].retired/recovered.v1` | two-person review workflow; identity-chain locks; lifecycle status transition guard |
| `withdraw_catalog_review` | `REVIEW_WITHDRAWN` / `catalog.review.withdrawn.v1` | only submitter; request state and `catalog.submit_review` |
| `submit_catalog_identity_lifecycle` | `PRODUCT[_MODEL|_VARIANT]_RETIRE/RECOVER_SUBMITTED`; event `catalog.product[._model|._variant].retire/recover.submitted.v1` | `catalog.submit_review` plus `catalog.retire` or `catalog.recover`; identity-chain lock; duplicate active request guard |

The review service prefixes `review_request_id` into the event payload. Identity lifecycle action/event names are selected from the closed `Product`, `ProductModel`, and `ProductVariant` type map, not arbitrary model strings.

This is a service-call-site inventory, not a claim that a complete repository-wide search for every raw SQL or test-only write has been performed. A final integration PR must include a repository-wide protected-table write inventory and prove there are no unreviewed application writers.

### 2.3 Closed payload registry baseline

The current call sites imply the following minimum payload schemas. These are the exact application-produced keys observed in the inspected service code; the final registry must version and validate them rather than accepting arbitrary JSON.

| Event type | Required payload keys | Additional validation |
|---|---|---|
| `catalog.governance.scope_created.v1` | `scope_id`, `scope_type` | scope type only CATEGORY/ENTITY; ID must equal aggregate ID |
| `catalog.governance.role_granted.v1` | `assignment_id`, `user_id`, `role`, `scope_id` | IDs must resolve to the created assignment/user/scope; role allowlist |
| `catalog.governance.role_revoked.v1` | same as grant | assignment must be the exact revoked row; state transition is active → revoked |
| `catalog.media.usage_added.v1` | `usage_id`, `asset_id`, `derivative_id`, `usage_role`, `position`, `is_primary` | usage, asset, derivative and exact owner revision must agree; approved asset and derivative ownership |
| `catalog.media.usage_removed.v1` | `usage_id`, `asset_id`, `derivative_id` | IDs must describe the usage row removed in this transaction |
| `catalog.publication_group.created.v1` | `group_id`, `group_public_id`, `review_request_ids` | non-empty unique request IDs; every request approved, PUBLISH, and represented by one group member |
| `catalog.revision.published.v1` | `publication_group_id`, `publication_group_public_id`, `review_request_id` | revision is exact member of the group/request and transitions DRAFT → PUBLISHED |
| `catalog.publication_group.published.v1` | `group_id`, `group_public_id`, `member_count`, `revision_ids` | IDs/count must match the group members and revisions published in the same transaction |
| `catalog.revision.submitted.v1` | `review_request_id`, `action`, `required_approvals` | review service adds request ID; action/approval count must match the persisted request |
| `catalog.review.started.v1` | `review_request_id` | request transitions SUBMITTED → IN_REVIEW |
| `catalog.review.approve.v1` / `catalog.review.reject.v1` | `review_request_id`, `decision_id`, `status`, `comment` | decision row, reviewer, request and resulting status must agree |
| `catalog.review.withdrawn.v1` | `review_request_id` | request transitions SUBMITTED/IN_REVIEW → WITHDRAWN by its submitter |
| `catalog.product.retired.v1` / `catalog.product.recovered.v1` (and model/variant equivalents) | `review_request_id`, `identity_type`, `identity_id`, `before_status`, `after_status`, `request_id`, `approved_by` | identity type allowlist; exactly two independent approvals; approved request applies the expected ACTIVE ↔ RETIRED transition |
| `catalog.product.retire.submitted.v1` / `catalog.product.recover.submitted.v1` (and model/variant equivalents) | `review_request_id`, `identity_type`, `identity_id`, `required_approvals` | identity type allowlist; required approvals exactly 2; one active lifecycle request |

For all review events, `review_request_id` is added by the shared review audit helper. The audit row's `entity_type/entity_id` and optional `revision_type/revision_id` remain separate from the JSON payload and must be cross-checked against the persisted review request. Empty payloads are valid only for the explicitly listed start/withdraw events. Extra keys should be rejected unless introduced by a new schema version.

## 3. Required envelope families

Use two distinct, versioned envelope families. Do not multiplex governance role mutations into generic domain-event append.

### 3.1 Domain audit + outbox append

Suggested envelope fields:

- `envelope_version`: fixed integer, initially 1
- `operation`: fixed literal `DOMAIN_EVENT_APPEND`
- `event_id`: UUID; unique replay key shared by audit and outbox
- `correlation_id`: UUID
- `actor_id`: positive user ID or explicit system-actor representation; never silently convert an untrusted/missing actor into an authorized system actor
- `action`: allowlisted action identifier
- `event_type`: allowlisted event type
- `entity_type`, `entity_id`: allowlisted entity label and positive ID
- `revision_type`, `revision_id`: either both absent or a supported revision label and positive ID
- `before_state`, `after_state`: nullable JSON objects
- `reason`: bounded text
- `payload`: JSON object, schema-validated per event type
- `authorization`: permission code plus exact authorized object/scope reference(s), as required by the event matrix below
- `key_id`: signer key identifier
- `signature`: HMAC/signature over the canonical envelope excluding the signature field

The signer must derive the action/event/entity/revision tuple from typed service inputs or a closed event registry. It must reject unknown event types, mismatched action/event pairs, unsupported entity/revision pairs, malformed payloads, and invalid revision ownership before signing.

The SQL verifier must independently enforce:
- known key ID and valid signature over one canonical byte representation;
- active actor (or a separately authenticated system principal with a narrow allowlist);
- supported event/action/entity/revision combinations;
- exact revision-to-identity ownership and existence, not merely positive IDs;
- event-specific authorization permission and scope against current active assignments, including GLOBAL/CATEGORY/ENTITY semantics;
- event-specific payload schema and bounded size;
- uniqueness/replay behavior: same event ID + byte-identical semantic envelope is idempotent; same event ID + any differing field is rejected;
- atomic insertion of audit and outbox rows with one event ID.

A valid signature is evidence that the trusted signer approved the envelope, not a replacement for database-side authorization and referential validation.

### 3.2 Catalog role grant/revoke

Use separate operations, for example `CATALOG_ROLE_GRANT` and `CATALOG_ROLE_REVOKE`, with closed field sets.

Grant envelope must bind:
- actor ID;
- target user ID;
- role from `CatalogRole.values`;
- immutable scope ID and its scope type/target;
- unique operation/request ID;
- key ID and signature.

Revoke envelope must bind:
- actor ID;
- exact assignment ID;
- expected user ID, role, and scope ID (to prevent a stale/misdirected operation);
- unique operation/request ID;
- key ID and signature.

The verifier must re-read and lock the scope and assignment rows, validate the actor and target user states, validate `catalog.permission_manage` for the actor in the exact target scope using the same scope semantics as Django, enforce the active-assignment uniqueness rule, preserve immutable assignment history, and enforce the last-GLOBAL-ADMIN invariant. Revoke must be idempotent only for a byte-identical already-completed operation; it must not silently revoke a different assignment.

Scope creation is a third distinct privileged operation if Runtime is to create scopes. GLOBAL scope creation remains bootstrap-only. Do not expose a generic scope insert routine.

## 4. Authorization matrix that must be encoded and tested

| Event family | Required permission/scope evidence | Additional invariant |
|---|---|---|
| Scope created | `catalog.permission_manage` on the exact target scope (or matching GLOBAL/CATEGORY/ENTITY grant) | only CATEGORY/ENTITY from app path; GLOBAL bootstrap-only |
| Role granted | `catalog.permission_manage` on exact immutable scope | active target user; role allowlist; no escalation beyond delegator's delegation authority; no unauthorized self-grant |
| Role revoked | `catalog.permission_manage` on assignment's exact scope | assignment identity immutable; last GLOBAL ADMIN cannot be removed |
| Media usage added/removed | `catalog.media_manage` on exact revision and its derived scope | revision exists, belongs to entity, is DRAFT; usage/asset/derivative constraints remain valid |
| Revision submitted | `catalog.submit_review` on exact revision; `catalog.merge_request` for MERGE | revision is DRAFT; required approval count and action combination valid |
| Review started | `catalog.review` on exact review target | request is SUBMITTED |
| Review approved/rejected | both `catalog.review` and `catalog.approve` on exact target | reviewer differs from submitter and creator; no duplicate/invalid decisions; approval threshold preserved |
| Review withdrawn | submitter identity plus `catalog.submit_review` on exact target | request is SUBMITTED/IN_REVIEW |
| Identity lifecycle submitted | `catalog.submit_review` plus `catalog.retire` or `catalog.recover` on exact identity | only Product/Model/Variant; two approvals; one active request; expected lifecycle state |
| Revision published | `catalog.publish` on each exact revision in the group | approved request, DRAFT revision, dependencies, endpoint locks, publication group context |
| Publication group created/published | authorization is the conjunction of `catalog.publish` on every member revision, not permission on the group row | all member requests/revisions and group state validated atomically |

**Important modeling note:** publication-group rows and governance-scope rows are not ordinary catalog identities. The signer/verifier must use an explicit aggregate allowlist and carry the member revision/scope evidence. It must not pretend that `CatalogPublicationGroup` or `CatalogScope` is a Product-like entity or accept arbitrary aggregate labels.

## 5. Critical unresolved policy/security findings

These are blockers to executable integration, not reasons to weaken the verifier.

### B-01 — Explicit delegation policy (RESOLVED BY OWNER DECISION)

The owner-approved policy supersedes the earlier open questions in this section:

1. Delegation is **independent**. Revoking or losing a Grantor's authority does not automatically revoke assignments previously granted by that Grantor.
2. **Self-grant is prohibited**, including apparently redundant role/scope assignments.
3. A Grantor may delegate only within the target scope for which the Grantor currently has effective `catalog.permission_manage` authority. A grant must not expand the Grantor's own effective permissions or scope.
4. No implicit lineage cascade, descendant revocation, or inherited expiry is permitted.
5. The grant record and Audit event must preserve the Grantor, Grantor role, target user, granted role, target Scope, and the exact active authority Assignment ID and authority Scope ID that permitted the grant.
6. Django and PostgreSQL must independently enforce these invariants. PostgreSQL must re-read the current Permission, RolePermission, Assignment, actor, target, and Scope rows; a valid signature or caller-supplied authority claim is not authorization.

The current `grant_catalog_role()` does not yet reject self-grant or persist the authorizing Assignment/Scope. `created_by` alone is insufficient. Authority selection is deterministic: choose the narrowest qualifying active `CATALOG_ADMIN` assignment for the target (exact ENTITY before matching CATEGORY before GLOBAL). The current uniqueness constraint permits at most one active assignment for a given user/role/scope. Django and PostgreSQL must apply this same precedence under the same lock order. Any future permission-bundle change that permits additional roles to manage permissions requires a versioned security-policy decision.

The role-permission registry currently maps `catalog.permission_manage` only to `CATALOG_ADMIN`. This is the current delegation ceiling, but future permission-bundle changes are security-policy changes and must preserve or explicitly revise the no-expansion rule.

### B-02 — Event-specific SQL authorization

The current proof harness did not establish the real permission/scope matrix for domain events. A generic “actor is active” check is insufficient. A generic permission code supplied inside the signed payload is also insufficient unless the signer derives it from a closed event registry and SQL validates it against current assignments.

### B-03 — Signer isolation

The previous harness review found signer and Runtime SQL client in one process. Module separation or separate Python classes do not create a security boundary. If the threat model includes arbitrary code execution in the Django process, the key must live behind a separate process/service or hardware/secret boundary with a narrow authenticated API. If the threat model is only arbitrary SQL under the Runtime DB identity, document precisely why the SQL injection path cannot read or invoke the signer secret. Do not claim protection from full Django-process compromise without isolation evidence.

### B-04 — Canonicalization and key lifecycle

Define one canonical serialization (UTF-8, deterministic object-key ordering, number/string/null rules, Unicode normalization policy, no duplicate JSON keys, bounded nesting/size) and test the exact bytes in Python and PostgreSQL. Add key IDs, rotation/overlap, revocation, and verifier-version compatibility before production. A single hard-coded proof key is not a production key-management design.

### B-05 — Concurrency and transaction semantics

The current Django services intentionally acquire locks in domain-specific orders (for example scope before assignment; identity chain before review/role-assignment; revisions/dependencies before publish authorization). The integration adapter must not acquire a conflicting lock order. The SQL routine must run on the same connection and transaction; no autonomous transaction, separate connection, or internal commit is allowed. Concurrent grant/revoke, review decision, lifecycle, and publication tests are mandatory.

## 6. Django adapter contract (proposed, not implemented)

Keep the current public domain-service signatures. Replace only the privileged persistence mechanism behind a narrow internal adapter.

Conceptual internal interfaces:

- `append_catalog_event(...)`: called only by the existing audit service after domain authorization and validation; accepts a typed/closed event specification, not arbitrary free-form SQL identifiers.
- `apply_catalog_role_grant(...)`: called only by `grant_catalog_role()` after the existing service has validated and locked the scope/actor/target; the verifier still rechecks current DB facts and delegation invariants.
- `apply_catalog_role_revoke(...)`: called only by `revoke_catalog_role()` after the existing service has selected the immutable assignment; the verifier rechecks exact assignment identity and last-admin invariant.
- `create_catalog_scope(...)`: separate, optional API; GLOBAL remains bootstrap-only.

The adapter must:
- require `connection.in_atomic_block` and fail closed otherwise;
- use the active Django connection/cursor only;
- pass a single canonical signed envelope as a bound parameter (never interpolate SQL);
- avoid any ORM save/bulk_create/update fallback on protected tables;
- translate verifier error codes into stable domain exceptions without leaking signature/key details;
- never log signatures, key material, or full sensitive payloads;
- preserve `record_catalog_event()` idempotent return semantics or explicitly version its internal contract;
- preserve audit/outbox same-transaction semantics;
- make test-only direct fixtures explicit and unavailable to Runtime code.

## 7. Integration test plan (Django + real PostgreSQL)

Run against disposable PostgreSQL using the real migrations and separate owner/migrator/runtime roles. SQLite tests remain useful for domain behavior but cannot prove PostgreSQL privilege boundaries.

### 7.1 Happy paths
1. Each event family produces exactly one audit row and one outbox row with matching event ID and expected aggregate/revision references.
2. Multi-revision publication produces one revision-published event per revision plus one group-published event, all in the publication transaction.
3. Role grant and revoke preserve assignment history, audit/outbox consistency, and exact actor/target/scope metadata.
4. Event retries with the same event ID and identical envelope are idempotent.
5. Explicitly supported system events use a dedicated principal/allowlist and never fall back from a missing actor.

### 7.2 Negative authorization and payload tests
1. Inactive, missing, forged, or unrelated actor.
2. Actor has permission in another category/entity but not the target scope.
3. Category permission applied to wrong category; entity permission applied to wrong entity.
4. Wrong permission for event type; signer cannot choose a weaker permission.
5. Unknown action/event/entity/revision labels; action/event mismatch.
6. Revision ID belongs to another identity; unsupported revision model; revision/entity pair mismatch.
7. Nonexistent or inactive target user; invalid role; forged scope ID.
8. Self-grant, grant of ADMIN by a non-delegating actor, and attempted privilege escalation.
9. Revoke of an assignment with mismatched expected user/role/scope; revoke last GLOBAL ADMIN.
10. Oversized payload, invalid JSON shape, duplicate keys, non-canonical bytes, malformed UUID, and invalid numeric/string representation.
11. Same event ID with a changed actor, event type, entity, revision, state, reason, or payload must be rejected.
12. GUC spoofing, `SET LOCAL`, caller-supplied permission claims, and transaction-local marker spoofing do not bypass verifier authorization.

### 7.3 Atomicity and concurrency
1. Force audit insert failure after domain write: domain write rolls back.
2. Force outbox insert failure after audit insert: both audit and domain write roll back.
3. Force role-grant audit/outbox failure: assignment insert rolls back.
4. Force role-revoke audit/outbox failure: revocation rolls back.
5. Concurrent same grant: exactly one active assignment and deterministic idempotent result.
6. Concurrent grant/revoke of same scope/assignment: no deadlock, duplicate active assignment, or lost audit.
7. Concurrent last-GLOBAL-ADMIN revocations: at least one active GLOBAL ADMIN remains.
8. Concurrent lifecycle submission/decision and publication: preserve existing lock order; no stale authorization or partial state.
9. Nested `transaction.atomic()` savepoint rollback and outer transaction rollback leave no committed signed write.
10. Runtime connection cannot perform direct INSERT/UPDATE/DELETE/TRUNCATE/DDL on protected tables or assume owner/migrator roles.

### 7.4 Test harness trust separation
- Prove the signer is not in the Runtime SQL client process or otherwise reachable from SQL-injection-controlled inputs.
- Prove the Runtime DB credential cannot read the signing secret.
- Prove the verifier credential/function ownership and `SECURITY DEFINER` search path are fixed and schema-qualified.
- Prove key rotation, key revocation, and replay retention behavior.
- Ensure the disposable proof's broad `SELECT` grants are not copied into production grants.

## 8. Required implementation sequence after approval

1. Implement the owner-approved B-01 delegation policy: independent grants, no self-grant, no authority expansion, exact authority Assignment/Scope provenance, and no hidden cascade.
2. Freeze the event registry and payload schemas, including explicit system actor policy and aggregate types.
3. Specify canonical envelope bytes and key lifecycle; choose signer isolation matching the threat model.
4. Implement SQL verifier functions and least-privilege grants in a new, reviewed migration; no production execution.
5. Implement Django adapter behind current services; no domain-service bypass.
6. Add PostgreSQL integration tests above and negative tests for every matrix row.
7. Run existing Catalog suite plus full project checks and concurrency tests.
8. Review generated migration SQL, ownership, grants, function search paths, and rollback behavior independently.
9. Keep PR Draft until explicit review/approval. Do not apply migrations or production grants as part of development proof.

## 9. Current conclusion

The current application has useful service-layer authorization and transaction semantics that should be retained. The proof harness demonstrates a candidate database privilege mechanism, but it does not yet demonstrate that the real Django service authorization, event schemas, role delegation rules, signer isolation, and concurrency behavior are safely integrated.

**Decision:** continue with design and test-contract refinement only. B-01 is resolved by the owner decision; B-02 through B-05 and the additional CPW gaps remain design gates. Do not implement the adapter, SQL functions, migrations, grants, or key management until the remaining gates are closed and the applicable implementation authorization is in place.


## 10. Reconciliation addendum — 2026-11-21

This addendum is authoritative where earlier text in v1 conflicts with it.

- The approved delegation policy is recorded in B-01 above; self-grant is prohibited, delegation is independent, and no revocation cascade exists.
- The exact authorizing Assignment ID and Scope ID are mandatory grant provenance. The target Assignment's `created_by` field is not sufficient.
- The current proof verifier does not independently evaluate `catalog.permission_manage` or the delegation ceiling; this remains a blocker for application integration.
- Runtime CATEGORY/ENTITY Scope creation requires its own signed verifier operation. GLOBAL Scope creation is bootstrap-only. The Scope trigger added in migration 0024 validates the ProductRelationship-specific shape but does not create a general INSERT authorization boundary.
- The first-admin bootstrap event must be added to the closed event registry or handled by a separately documented owner-only audit path.
- Actor snapshot/retention, closed event schemas, aggregate/revision truthfulness, Outbox delivery ownership, and the complete six-table privilege matrix remain required design gates.
- See `CATALOG_PROTECTED_WRITE_PATH_AUDIT_v2.md` for the repository-wide source inventory and reconciled acceptance matrix.

No application code, migration, database role/grant, credential, key, deployment, or merge is authorized by this addendum.


## 11. Event registry reference

`CATALOG_SIGNED_EVENT_REGISTRY_v1.md` is the current source-derived action/event/aggregate/payload baseline. `CATALOG_GOVERNANCE_PROTECTED_OPERATION_CONTRACT_v1.md` defines the separate Scope-create, bootstrap, Actor-snapshot, and Outbox-worker boundaries. It includes the bootstrap event and explicit aggregate types for Scope and PublicationGroup. Where the earlier payload table in §2.3 differs from that registry, the registry governs the proposed event contract. The registry remains a design artifact until its positive/negative PostgreSQL integration tests pass.


## 12. Cryptographic key-separation reference

The HMAC proof stores the shared signing/verifying secret in PostgreSQL and therefore does not prove asymmetric signer/verifier key separation. The preferred candidate is Ed25519 with the private key outside PostgreSQL and public verification keys in the database. See `CATALOG_SIGNED_WRITE_CRYPTOGRAPHIC_DESIGN_REVIEW_v1.md`; do not freeze the production envelope implementation until the disposable extension proof and independent review pass.


## Implementation authorization update — 2026-11-21

The user has authorized branch-level implementation of the Product identity-category architecture and its governed transfer workflow. The existing service and signed-write contracts remain the acceptance baseline. Product identity-category authority is now implemented in migration 0036. The Django signer/adapter, production-compatible Ed25519 verifier integration, operation-specific Category transfer payload, and actual Runtime-role PostgreSQL integration remain open gates. No production database, key, credential, grant, deployment, or merge action is authorized.
