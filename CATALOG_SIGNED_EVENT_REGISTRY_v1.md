# PinMarket — Signed Catalog Event Registry v1

**Status:** Design contract derived from current production call sites; implementation not authorized  
**Branch:** `architecture/reconciliation-v3.2`  
**Source HEAD reviewed:** `88c80e429940d6367ead1ac73b3dedc547c823a5`  
**Related:** `CATALOG_PROTECTED_WRITE_PATH_AUDIT_v2.md`, `DJANGO_SIGNED_CATALOG_WRITE_CONTRACT_v1.md`, `POSTGRES_PRIVILEGED_WRITE_BOUNDARY_DECISION_v2.md`

## 1. Registry rules

This registry replaces free-form event labels and payloads accepted by `record_catalog_event()`.

Every accepted event must bind:

- exact `action` and `event_type` pair;
- exact aggregate type and positive aggregate ID;
- optional revision type and ID as an all-or-none pair;
- authenticated active Actor identity (or an explicitly allowlisted system principal);
- event-specific payload object with exact keys and strict types;
- event-specific before/after state contract;
- event/correlation IDs and schema version;
- semantic checks against the authoritative rows inside the same transaction.

Unknown actions, event types, aggregate types, revision types, payload keys, or action/event combinations are rejected. Payloads must be JSON objects, not arbitrary JSON values. IDs are positive integers unless the schema explicitly defines a UUID string. No string-to-integer coercion is allowed. The event schema version is part of the signed envelope and Outbox record.

The table below records the current production values observed in source. Governance grant payloads are intentionally shown with the additional provenance fields required by the approved delegation policy; those fields are **not yet implemented** in the current source.

## 2. Event registry

| Action | Event type | Aggregate type | Revision | Payload schema | Semantic validation |
|---|---|---|---|---|---|
| `CATALOG_SCOPE_CREATED` | `catalog.governance.scope_created.v1` | `catalog.catalogscope` | None | `scope_id:int, scope_type:CATEGORY\|ENTITY` | Scope ID equals aggregate ID; exact valid target shape; target exists; no GLOBAL from Runtime; authorizing permission evidence is valid |
| `CATALOG_ROLE_GRANTED` | `catalog.governance.role_granted.v1` | `catalog.catalogscope` | None | `assignment_id:int, user_id:int, role:CatalogRole, scope_id:int, grantor_user_id:int, grantor_role:CatalogRole, authority_assignment_id:int, authority_scope_id:int` | Assignment is newly created and active; assignment target/role/scope match payload; Grantor is active; target active; Grantor is not target; exact authority Assignment is active and grants `catalog.permission_manage` over target scope; no authority expansion |
| `CATALOG_ROLE_REVOKED` | `catalog.governance.role_revoked.v1` | `catalog.catalogscope` | None | `assignment_id:int, user_id:int, role:CatalogRole, scope_id:int, revoker_user_id:int, revoker_role:CatalogRole, authority_assignment_id:int, authority_scope_id:int` | Exact immutable assignment transitions active→revoked; payload matches persisted assignment and revocation authority evidence; last GLOBAL ADMIN remains |
| `CATALOG_ADMIN_BOOTSTRAPPED` | `catalog.governance.admin_bootstrapped.v1` | `catalog.catalogscope` | None | `assignment_id:int, user_id:int` | Owner/migrator-only one-time bootstrap; GLOBAL Scope; active superuser; no prior active global ADMIN; never callable as ordinary Runtime |
| `CATALOG_MEDIA_USAGE_ADDED` | `catalog.media.usage_added.v1` | Owning Catalog identity type | Exact owner revision | `usage_id:int, asset_id:positive-int-string, derivative_id:positive-int-string, usage_role:string, position:int, is_primary:boolean` | Usage, asset, derivative and exact owner revision agree; asset approved for Catalog use; derivative belongs to asset; revision is DRAFT |
| `CATALOG_MEDIA_USAGE_REMOVED` | `catalog.media.usage_removed.v1` | Owning Catalog identity type | Exact owner revision | `usage_id:int, asset_id:positive-int-string, derivative_id:positive-int-string` | IDs describe the exact usage removed; owner revision is DRAFT; published usage cannot be removed |
| `PUBLICATION_GROUP_CREATED` | `catalog.publication_group.created.v1` | `catalog.catalogpublicationgroup` | None | `group_id:int, group_public_id:uuid-string, review_request_ids:int[]` | Group ID equals aggregate ID; request IDs unique/non-empty; each request approved PUBLISH; each exact revision is represented once in the group |
| `REVISION_PUBLISHED` | `catalog.revision.published.v1` | Owning Catalog identity type | Exact published revision | `publication_group_id:int, publication_group_public_id:uuid-string, review_request_id:int` | Revision is an exact group member/request target; DRAFT→PUBLISHED; dependencies and publish permission revalidated |
| `PUBLICATION_GROUP_PUBLISHED` | `catalog.publication_group.published.v1` | `catalog.catalogpublicationgroup` | None | `group_id:int, group_public_id:uuid-string, member_count:int, revision_ids:int[]` | Group ID equals aggregate ID; member count and ordered revision IDs equal persisted members; all members published atomically |
| `REVISION_SUBMITTED` | `catalog.revision.submitted.v1` | Owning Catalog identity type | Exact submitted revision | `review_request_id:int, action:PUBLISH\|MERGE, required_approvals:int` | Request points to exact revision; revision DRAFT; action/approval count match request; MERGE is sensitive and requires two approvals |
| `REVIEW_STARTED` | `catalog.review.started.v1` | Request target identity type | Exact revision when request targets a revision; otherwise None | `review_request_id:int` | Request transitions SUBMITTED→IN_REVIEW; exact request target and actor authorization |
| `REVIEW_APPROVE` | `catalog.review.approve.v1` | Request target identity type | Exact revision when request targets a revision; otherwise None | `review_request_id:int, decision_id:int, status:IN_REVIEW\|APPROVED\|APPLIED, comment:string` | Decision row belongs to request and Actor; reviewer distinct from submitter/creator; approval count and resulting status match request |
| `REVIEW_REJECT` | `catalog.review.reject.v1` | Request target identity type | Exact revision when request targets a revision; otherwise None | `review_request_id:int, decision_id:int, status:REJECTED, comment:string` | Decision row belongs to request and Actor; reviewer distinct from submitter/creator; request transitions to REJECTED |
| `REVIEW_WITHDRAWN` | `catalog.review.withdrawn.v1` | Request target identity type | Exact revision when request targets a revision; otherwise None | `review_request_id:int` | Actor is request submitter; request transitions SUBMITTED/IN_REVIEW→WITHDRAWN |
| `PRODUCT_CATEGORY_TRANSFER_SUBMITTED` | `catalog.product_category_transfer.submitted.v1` | `catalog.productcategorytransfer` | None | `transfer_request_id:int, product_id:int, source_category_id:int, target_category_id:int, required_approvals:2` | New transfer aggregate; Product's locked current category equals immutable source; target is a different valid published leaf; submitter is authorized in source scope |
| `PRODUCT_CATEGORY_TRANSFER_SOURCE_APPROVED` | `catalog.product_category_transfer.source_approved.v1` | `catalog.productcategorytransfer` | None | `transfer_request_id:int, product_id:int, source_category_id:int, target_category_id:int, decision_id:int, reviewer_user_id:int, authority_assignment_id:int, authority_scope_id:int, decision_side:SOURCE` | Exact SOURCE CATEGORY-scoped active CATALOG_ADMIN authority; permission_manage; reviewer is not submitter; distinct from target reviewer; request/source remain current |
| `PRODUCT_CATEGORY_TRANSFER_TARGET_APPROVED` | `catalog.product_category_transfer.target_approved.v1` | `catalog.productcategorytransfer` | None | Same decision keys with `decision_side:TARGET` | Exact TARGET CATEGORY-scoped active CATALOG_ADMIN authority; permission_manage; reviewer is not submitter and differs from source reviewer; request/source/target remain eligible |
| `PRODUCT_CATEGORY_TRANSFER_REJECTED` | `catalog.product_category_transfer.rejected.v1` | `catalog.productcategorytransfer` | None | `transfer_request_id:int, product_id:int, source_category_id:int, target_category_id:int, decision_id:int, reviewer_user_id:int, authority_assignment_id:int, authority_scope_id:int, decision_side:SOURCE\|TARGET` | Exact side authority and request; rejection is append-only and terminal; no Product category mutation |
| `PRODUCT_CATEGORY_TRANSFER_COMMITTED` | `catalog.product_category_transfer.committed.v1` | `catalog.productcategorytransfer` | None | `transfer_request_id:int, product_id:int, source_category_id:int, target_category_id:int, source_decision_id:int, target_decision_id:int, source_reviewer_user_id:int, target_reviewer_user_id:int, source_authority_assignment_id:int, target_authority_assignment_id:int, submitter_user_id:int, assignment_history_id:int` | Both exact side approvals persist from distinct eligible reviewers; Product still has source category; target remains valid leaf; exact authority provenance is retained; Product category update, one history row, Audit and Outbox are atomic and idempotent |
| `PRODUCT_RETIRED` | `catalog.product.retired.v1` | `catalog.product` | None | `review_request_id:int, identity_type:catalog.product, identity_id:int, before_status:ACTIVE, after_status:RETIRED, request_id:int, approved_by:int[]` | Exact identity/request; two independent approvals; ACTIVE→RETIRED; approved_by equals persisted approvers |
| `PRODUCT_RECOVERED` | `catalog.product.recovered.v1` | `catalog.product` | None | Same lifecycle keys; `before_status:RETIRED, after_status:ACTIVE` | Exact identity/request; two independent approvals; RETIRED→ACTIVE |
| `PRODUCT_MODEL_RETIRED` | `catalog.product_model.retired.v1` | `catalog.productmodel` | None | Same lifecycle keys with `identity_type:catalog.productmodel` | Exact identity/request; two independent approvals; ACTIVE→RETIRED |
| `PRODUCT_MODEL_RECOVERED` | `catalog.product_model.recovered.v1` | `catalog.productmodel` | None | Same lifecycle keys with `identity_type:catalog.productmodel` | Exact identity/request; two independent approvals; RETIRED→ACTIVE |
| `PRODUCT_VARIANT_RETIRED` | `catalog.product_variant.retired.v1` | `catalog.productvariant` | None | Same lifecycle keys with `identity_type:catalog.productvariant` | Exact identity/request; two independent approvals; ACTIVE→RETIRED |
| `PRODUCT_VARIANT_RECOVERED` | `catalog.product_variant.recovered.v1` | `catalog.productvariant` | None | Same lifecycle keys with `identity_type:catalog.productvariant` | Exact identity/request; two independent approvals; RETIRED→ACTIVE |
| `PRODUCT_RETIRE_SUBMITTED` | `catalog.product.retire.submitted.v1` | `catalog.product` | None | `review_request_id:int, identity_type:catalog.product, identity_id:int, required_approvals:2` | Exact identity; request action RETIRE; two approvals required |
| `PRODUCT_RECOVER_SUBMITTED` | `catalog.product.recover.submitted.v1` | `catalog.product` | None | Same submission keys | Exact identity; request action RECOVER; two approvals required |
| `PRODUCT_MODEL_RETIRE_SUBMITTED` | `catalog.product_model.retire.submitted.v1` | `catalog.productmodel` | None | Same submission keys with ProductModel type | Exact identity; request action RETIRE; two approvals required |
| `PRODUCT_MODEL_RECOVER_SUBMITTED` | `catalog.product_model.recover.submitted.v1` | `catalog.productmodel` | None | Same submission keys with ProductModel type | Exact identity; request action RECOVER; two approvals required |
| `PRODUCT_VARIANT_RETIRE_SUBMITTED` | `catalog.product_variant.retire.submitted.v1` | `catalog.productvariant` | None | Same submission keys with ProductVariant type | Exact identity; request action RETIRE; two approvals required |
| `PRODUCT_VARIANT_RECOVER_SUBMITTED` | `catalog.product_variant.recover.submitted.v1` | `catalog.productvariant` | None | Same submission keys with ProductVariant type | Exact identity; request action RECOVER; two approvals required |

### 2.1 Aggregate identity allowlist

For events whose aggregate is a Catalog identity, the allowlist is: `catalog.category`, `catalog.product`, `catalog.productmodel`, `catalog.productvariant`, `catalog.attributedefinition`, `catalog.attributechoice`, `catalog.brand`, `catalog.variantpackage`, and `catalog.productrelationship`. Special aggregates are separately allowlisted as `catalog.catalogscope`, `catalog.catalogpublicationgroup`, and the dedicated transfer aggregate `catalog.productcategorytransfer`; the transfer aggregate is not a generic Catalog identity and has its own exact event/payload allowlist. No other `catalog.*` label is implicitly accepted.

### 2.2 Revision type allowlist

The current review service recognizes these revision models:

- `catalog.categoryrevision`
- `catalog.productrevision`
- `catalog.productmodelrevision`
- `catalog.productvariantrevision`
- `catalog.attributedefinitionrevision`
- `catalog.attributechoicerevision`
- `catalog.brandrevision`
- `catalog.variantpackagerevision`
- `catalog.productrelationshiprevision`

The aggregate identity must be the exact owning identity of the revision. The event registry must not accept an arbitrary model label or an arbitrary revision ID.

### 2.3 State snapshot contract
- Product Category transfer submission records immutable Product/source/target IDs and the two-side approval requirement.
- A side approval/rejection records the exact reviewer, decision side, authority Assignment ID, and authority Scope ID. Source and target decisions are independently validated; GLOBAL authority is not a substitute.
- Transfer commit records the exact source→target transition and one assignment-history ID. The Product identity update, history row, Audit, and Outbox event must be atomic; retries must resolve to the same semantic event.

- Governance Scope creation: `after_state` includes `scope_id` and `scope_type`.
- Role grant: `after_state` includes the created `assignment_id`, `user_id`, `role`, and `is_active=true`; the delegation provenance fields must also be included in the immutable audit payload.
- Role revoke: `before_state` records active assignment identity; `after_state` records the same identity with `is_active=false`. Authority evidence is retained in the event payload.
- Bootstrap: `after_state` includes `assignment_id`, `user_id`, and `role=CATALOG_ADMIN`.
- Identity lifecycle completion: `before_state` and `after_state` include lifecycle status, changed timestamp, and changed-by user ID.
- Other event families may omit before/after state only where the row above explicitly defines a transition that is fully cross-checked against authoritative rows. Missing state must not be silently treated as an empty object.

## 3. Common envelope fields and validation

The signed envelope must include at least:

- envelope version and operation literal;
- event ID and correlation ID;
- Actor type and stable Actor user-ID snapshot;
- action and event type;
- aggregate type and ID;
- optional revision type and ID;
- before/after state;
- reason;
- exact payload object;
- event schema version;
- signer key ID, expiry, nonce, and signature.

The signature binds every field above except the signature bytes themselves. Event ID reuse is idempotent only when the complete semantic envelope is byte-identical/canonically identical. A changed Actor, aggregate, revision, state, reason, payload, event type, or schema version under the same event ID is rejected.

## 4. Important current-source mismatches

The following requirements are not implemented yet:

1. `record_catalog_event()` does not enforce this closed registry or exact payload schemas.
2. Governance grant/revoke events do not yet carry Grantor role, authorizing Assignment ID, or authority Scope ID.
3. The bootstrap event exists in source but was missing from the prior closed event inventory.
4. Actor is nullable and may be set NULL on User deletion; immutable Actor snapshots are absent.
5. The helper does not fully re-fetch and semantically validate every aggregate/revision/state transition.
6. The PostgreSQL proof routine currently accepts broad domain-event labels/payloads and does not implement this registry.

These are acceptance gaps. This document is a design artifact, not permission to implement or deploy the verifier.

## 5. Required tests

- Every registered action/event pair has a positive test and every unknown/mismatched pair has a negative test.
- Exact payload keys/types are enforced; missing/extra keys, wrong types, duplicate JSON keys, oversized values, malformed UUIDs, and non-object payloads are rejected.
- Every aggregate/revision pair is tested for existence, ownership, and event-specific state.
- Bootstrap is one-time and owner/migrator-only.
- Grant/revoke includes exact authority provenance and independent delegation semantics.
- Event ID retries with identical envelope are idempotent; any semantic alteration is rejected.
- Domain mutation + Audit + Outbox append roll back atomically under forced failure.
- All positive/negative tests run under the actual least-privilege Runtime login on PostgreSQL.

## 6. Non-authorization

No code, migration, database role/grant, key, credential, deployment, production data, or PR readiness change is authorized by this registry.


## Implementation authorization update — 2026-11-21

The user has authorized implementation on the active architecture branch. The Product Category transfer event family above is now an implementation target, not a proposal awaiting branch-level authorization. Its payloads and invariants remain closed and exact; do not widen them or substitute GLOBAL authority. The current Product identity-category slice is implemented in migration 0036. Transfer event signing, PostgreSQL re-evaluation, append-only assignment history, and Django adapter integration remain unimplemented gates. This branch authorization does not authorize production keys, database grants, migrations, deployment, or merge.


## Implementation update — 2026-11-22

The first application-layer registry increment is now implemented on `architecture/reconciliation-v3.2`:

- `catalog/services/event_registry.py` defines the closed action/event, aggregate, revision, and exact payload-key/type registry for the currently inventoried Catalog Audit/Outbox event families, including the Category Transfer lifecycle family.
- `record_catalog_event()` now rejects unknown action/event pairs, wrong aggregate/revision combinations, non-object payloads, missing/extra payload keys, and invalid payload field types/values. It also requires an active authenticated Actor.
- Governance role grant/revoke events now carry the exact authorizing Assignment/Scope provenance required by the approved delegation policy.
- This increment is intentionally limited to the Django append boundary. It does not claim PostgreSQL-independent semantic authorization, signed-envelope verification, production key custody, database least-privilege grants, or Outbox delivery readiness. Those remain separate gates.
