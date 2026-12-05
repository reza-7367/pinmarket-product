# Catalog Lock-Order Schedule Coverage Reconciliation

**Date:** 2026-12-05  
**Repository:** `reza-7367/pinmarket-product`  
**Branch:** `feature/f1-provisioning-installer`  
**Purpose:** Reconcile the concurrency schedules required by `CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md` with the current source test inventory, so the next engineering batch adds only missing coverage.

> This is a source/test-inventory review. Test-method presence is not a fresh passing result. Historical CI evidence is named with its tested commit and scope. No test or workflow was run to create this report.

## 1. Executive disposition

**C8.1 remains OPEN / BLOCKING.** Service-level lock-order corrections and several independent-connection PostgreSQL tests exist, but the full lock graph is not proven acyclic. The actual non-owner Runtime privilege matrix against the migrated Django schema is also not proven.

The existing source should not be re-audited from scratch. The next test batch should target only the uncovered or partial schedules below, after confirming that the relevant code has not changed.

## 2. Schedule coverage matrix

| Required schedule from lock plan §5 | Current source evidence | Coverage disposition | Remaining work |
|---|---|---|---|
| 1. Relationship revision creation vs publication of a pinned endpoint revision | `catalog/test_relationships.py`: `test_endpoint_revision_locks_match_publication_identity_order` verifies revision sort order; `test_relationship_edit_and_publication_do_not_invert_revision_identity_assignment` exercises concurrent edit/publication of a relationship aggregate. | **PARTIAL** | Add or justify away a two-connection schedule for endpoint revision publication versus relationship revision creation; do not duplicate the existing relationship-aggregate race. |
| 2. VariantPackage creation vs Product-family publication/lifecycle | `catalog/test_publication.py`: `test_concurrent_variant_package_creation_and_publication_do_not_invert_identity_assignment`. | **PRESENT — verify against the chosen regression run** | Preserve this test; no duplicate schedule. Confirm it remains in the focused regression selected for the batch. |
| 3. VariantPackageRevision creation vs ProductVariantRevision publication | `catalog/test_variant_packages.py`: `test_package_revision_locks_identity_and_package_before_permission` verifies source lock order and that the immutable published pin is not row-locked. | **PARTIAL / REASSESS NECESSITY** | Inspect whether the competing publication can target the same revision or only a distinct current revision. If the immutable published pin cannot participate in a wait cycle, document why the proposed concurrency schedule is unnecessary rather than adding a redundant test. |
| 4. CategoryAttribute creation vs AttributeDefinition ENTITY Scope creation | No matching independent-connection test found in the inspected current Catalog test modules. The service lock-order correction is recorded in the lock plan. | **OPEN** | Add a deterministic two-connection test for the shared AttributeDefinition identity / Scope / Assignment chain, with final authorization revalidation. |
| 5. Existing ProductRelationship edit vs ProductRelationship ENTITY Scope creation | Relationship edit/publication concurrency tests exist, but no test was found that races an edit against ENTITY Scope creation for the same ProductRelationship. | **OPEN** | Add a two-connection schedule covering the relationship identity → Scope → Assignment ordering and stale-target revalidation. |
| 6. Scope creation vs Category Transfer changing Product.category | Category Transfer has schema/trigger foundations and synthetic verifier proof, but no Django SUBMIT/DECIDE/APPLY service exists. | **BLOCKED BY C8.2 INTEGRATION** | Do not fabricate a service-level test before the typed verifier adapter exists. After integration, test Category endpoints → Product → transfer aggregate → authority Assignment against Scope creation. |
| 7. Scope creation vs grant/revoke on the same existing Scope/authority Assignment | `catalog/test_governance.py`: `test_existing_scope_lookup_locks_scope_before_actor_assignment` covers Scope lookup waiting behind a grant-held Scope lock. | **PARTIAL** | Add the corresponding revoke/authority-revocation interleaving and assert the losing command revalidates the actor's own current authority. |
| 8. Concurrent Scope creation for one target, different valid Actors, and revocation racing the loser | `catalog/test_governance.py`: `test_concurrent_same_category_scope_creation_is_idempotent` uses two valid administrators; `test_concurrent_category_scope_inserts_wait_then_unique_index_rejects_duplicate` covers unique-index conflict behavior. | **PARTIAL** | Add authority revocation while one valid Actor loses the unique-target race; prove the loser cannot return/use the winner's Scope without rechecking its own authority. |
| 9. Multi-member publication groups supplied in opposite input orders | `catalog/test_publication.py`: `test_publication_revision_row_locks_ignore_member_position_order` verifies deterministic revision lock order independent of member position. | **PARTIAL** | Add an independent-connection opposite-input-order race only if the existing revision sort test and current publication lock implementation do not already prove the shared-row wait behavior. |
| 10. Review decision, withdrawal, and publication-group creation around the same request/target | ReviewRequest serialization and publication tests exist, but no matching combined two-connection schedule was found in the inspected test inventory. | **OPEN** | Add the minimum pairwise schedules that can contend on the same ReviewRequest/decision/group rows; assert one legal terminal outcome and atomic Audit/Outbox state. |
| 11. Media attach/remove and media-rights review with overlapping Asset/Derivative/Usage rows | `catalog/test_media.py`: `test_media_removal_and_publication_do_not_invert_owner_assignment_locks` covers removal vs publication. | **PARTIAL** | Add rights-review/asset-state interleavings with attach/remove only where they share mutable rows; do not repeat the existing remove/publication schedule. |
| 12. Every schedule under the actual least-privilege Runtime identity | Existing CI uses a disposable PostgreSQL setup; the reviewed status says actual Runtime effective grants and real-schema signed verifier integration are not established. | **BLOCKED BY C8.1 PRIVILEGE / VERIFIER GATE** | Run only after the real Runtime identity, fixed verifier API, and exact grant matrix are implemented in an isolated CI job. A `postgres`-user test is not acceptance evidence. |

## 3. Additional concurrency evidence already present

These tests are useful existing coverage and must not be duplicated without a new defect or code change:

- `catalog/test_governance.py::test_reversed_object_orders_lock_all_assignments_without_deadlock` — reversed multi-object permission order.
- `catalog/test_governance.py::test_inactive_assignment_is_locked_and_re_resolved_after_concurrent_revocation` — final authority re-resolution after a concurrent revoke.
- `catalog/test_governance.py::test_scope_creation_waits_for_category_identity_before_authority` — Category identity precedes ENTITY Scope/authority work.
- `catalog/test_governance.py::test_concurrent_same_category_scope_creation_is_idempotent` — two valid Actors, one resulting Scope.
- `catalog/test_publication.py::test_concurrent_brand_alias_and_publication_do_not_invert_owner_assignment_locks`.
- `catalog/test_publication.py::test_product_revision_creation_and_brand_publication_use_consistent_lock_order`.
- `catalog/test_publication.py::test_concurrent_variant_package_creation_and_publication_do_not_invert_identity_assignment`.
- `catalog/test_relationships.py::test_relationship_edit_and_publication_do_not_invert_revision_identity_assignment`.
- `catalog/test_gtin.py::test_gtin_request_and_approval_do_not_invert_revision_assignment_current_locks`.
- `catalog/test_gtin.py::test_direct_reassignment_approval_locks_revisions_before_current_assignment`.
- `catalog/test_gtin.py::test_concurrent_assignments_for_same_gtin_wait_on_pending_identifier_index`.
- `catalog/test_media.py::test_media_removal_and_publication_do_not_invert_owner_assignment_locks`.
- `catalog/test_publication.py::test_child_revision_waits_for_parent_category_identity_lock` is in the publication test module's Category hierarchy concurrency class.

The service-level Assignment lock batch was included in PostgreSQL full Catalog/Measurement run **45010691417** on tested source commit `e13121e4353d8421f94d1bb30bd0d0e75d4e4773`. This is historical evidence for that code SHA; it is not proof of the complete global graph or of current Runtime grants.

## 4. Database-level gates that test-method coverage does not close

The lock plan's later sections identify lock edges that application service tests cannot constrain for arbitrary direct SQL:

1. Trigger-acquired owner/parent locks where the SQL statement has already targeted a child/request row.
2. FK key-share checks, including deferred checks at transaction end.
3. Partial unique-index waits and conflict/retry savepoint behavior.
4. Sequence, schema, relation-owner and role-membership privileges.
5. Direct Runtime INSERT/UPDATE/DELETE/TRUNCATE and function EXECUTE dispositions on every trigger-sensitive table, not only Scope/Assignment/Audit/Outbox.
6. Effective grants under a fresh, actual non-owner Runtime connection against the actual Django schema.

The disposable PostgreSQL schema-inventory harness and synthetic grant proof are useful prototypes. They are not evidence that an existing Runtime database identity has the required privileges.

## 5. Recommended next focused batch

1. Preserve and do not rewrite the existing passing service-order tests.
2. Implement the missing/partial application schedules in rows 1, 4, 5, 7, 8, 9, 10, and 11 only after a source-level confirmation of the exact shared rows and lock prefixes. Reassess row 3 before deciding whether it needs a test.
3. Keep row 6 blocked until the typed Category Transfer verifier adapter exists.
4. Keep row 12 blocked until the actual Runtime identity and verifier integration exist.
5. After this coherent batch, run the smallest affected PostgreSQL test modules; run the full Catalog/Measurement regression once at the end of the coherent lock-order batch. Do not run Full Suite.
6. Update this matrix, `CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md`, `CATALOG_IMPLEMENTATION_STATUS.md`, and the root `CATALOG_MASTER_ROADMAP.md` after the batch, recording exact tested commit and results.

## 6. Safety boundary

This report does not authorize verifier DDL, migration, role/grant changes, key/credential provisioning, Runtime configuration changes, production data operations, deployment, merge, or Feature Flag changes. Do not weaken owner-only guards or add ORM fallback writes to make tests pass.
