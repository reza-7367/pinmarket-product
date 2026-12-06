# Catalog Lock-Order Schedule Coverage Reconciliation

**Date:** 2026-12-05  
**Repository:** `reza-7367/pinmarket-product`  
**Branch:** `feature/f1-provisioning-installer`  
**Purpose:** Reconcile the concurrency schedules required by `CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md` with the current source test inventory, so the next engineering batch adds only missing coverage.

> The initial matrix was created from a source/test-inventory review; test-method presence alone was not treated as a pass. The execution evidence was appended later and is consolidated in the current checkpoint below. Historical CI evidence is named with its tested scope. No new test or workflow was run during this documentation reconciliation.

**Current C8.1 execution checkpoint — 2026-12-05 (baseline before direct-DML trigger reconciliation: 6829ad73bfc3c9400e5f3c23b5ac348b09d7fc96)**

C8.1 remains **OPEN / BLOCKING**. Focused PostgreSQL 18.6 / PostGIS 3.6.4 evidence:

- **PASS:** schedule rows 2, 4, 5, 7, 8 and 11, with exact runs #18, #19, #22, #24, #25 and #28.
- **PASS:** row 10, three same-ReviewRequest schedules in Actions run #16 (47545642030).
- **CLOSED by scoped structural proof:** rows 1, 3 and 9. These are limited application-service proofs, not global database lock-graph closure.
- **BLOCKED:** rows 6 and 12 pending the Category Transfer/verifier/Runtime prerequisites.
- **Still OPEN:** actual-schema FK/key-share/deferred-constraint, trigger, unique-index and sequence wait graph; direct-DML dispositions; signed verifier integration; and effective privileges under an actual non-owner Runtime login.

Django checks and makemigrations --check --dry-run passed in the focused runs. The non-fatal gis.W001 warning from runner GDAL 3.8.4 remains. Full Catalog/Measurement regression and Full Suite were intentionally not run for these focused schedules.

**Next work:** continue read-only actual-schema database lock-graph reconciliation, then the Runtime effective-privilege proof. Reuse existing passing tests; do not repeat them. Do not start C8.2 Category Transfer implementation until C8.1 and verifier/Scope/bootstrap prerequisites are closed. This checkpoint supersedes older interim notes in this document that describe these focused schedules as pending or unexecuted.

---

## 1. Executive disposition

**C8.1 remains OPEN / BLOCKING.** Service-level lock-order corrections and several independent-connection PostgreSQL tests exist, but the full lock graph is not proven acyclic. The actual non-owner Runtime privilege matrix against the migrated Django schema is also not proven.

The existing source should not be re-audited from scratch. The next test batch should target only the uncovered or partial schedules below, after confirming that the relevant code has not changed.

## 2. Schedule coverage matrix

| Required schedule from lock plan §5 | Current source evidence | Coverage disposition | Remaining work |
|---|---|---|---|
| 1. Relationship revision creation vs publication of a pinned endpoint revision, for new and existing ProductRelationship identities | `catalog/services/relationships.py::create_product_relationship_revision()` and `catalog/services/publication.py::_validate_dependencies()` acquire endpoint revision locks using the same `(typed level, identity PK, revision PK)` ordering, then use the same `require_identity_set_effectively_active()` Product → Model → Variant identity-chain lock helper. Existing-relationship edit locks its relationship identity only after endpoint revisions/identities; publication locks the relationship owner only after endpoint revisions/identities. New-relationship creation has no pre-existing relationship identity row to contend on and inserts it only after the shared endpoint prefix. Existing regressions: `test_endpoint_revision_locks_match_publication_identity_order` and `test_relationship_edit_and_publication_do_not_invert_revision_identity_assignment`. | **CLOSED — service-level lock-prefix proof; no additional race justified** | Preserve both existing tests. A new-relationship insert adds no pre-existing relationship-identity lock before the shared endpoint prefix, so it cannot introduce the reverse edge in this schedule. This is limited to the application-service lock prefix; FK/trigger/unique-index waits remain part of the global C8.1 database-level gate. |
| 2. VariantPackage creation vs Product-family publication/lifecycle | Current branch contains `test_concurrent_variant_package_creation_and_publication_do_not_invert_identity_assignment`: independent workers, publication holds Product-family identity chain, package creator is observed waiting via `pg_stat_activity`, both operations complete. | **PASS — exact independent-connection PostgreSQL test passed on PostgreSQL 18.6 / PostGIS 3.6.4 (Actions run #18)** | Preserve the passing exact method; do not add a duplicate or run the full publication module. See the execution checkpoint below. |
| 3. VariantPackageRevision creation vs ProductVariantRevision publication | Creation reads an immutable PUBLISHED pin without locking it, then locks Product-family identities → VariantPackage → Assignment; publication locks target DRAFT revisions → same Product-family identities → VariantPackage owner → publish Assignments. A new package revision cannot already be a publication-group member. | **CLOSED — scoped service-level structural proof; no valid opposite-order shared-row schedule** | Preserve `test_package_revision_locks_identity_and_package_before_permission`. No duplicate race test; implicit FK/deferred/trigger/unique-index waits remain in the global C8.1 gate. |
| 4. CategoryAttribute creation vs AttributeDefinition ENTITY Scope creation | `catalog/services/revisions.py::create_category_attribute()` locks CategoryRevision → AttributeDefinition → final edit-draft Assignment authorization; `catalog/services/authorization.py::get_or_create_catalog_scope()` locks/re-reads AttributeDefinition → existing Scope (if present) → current scope-management Assignment. Existing test: `catalog/test_governance.py::CatalogAttributeScopeLockOrderTests::test_category_attribute_and_entity_scope_creation_serialize_on_definition_identity` uses independent PostgreSQL connections and confirms a real wait on `catalog_attributedefinition` through `pg_stat_activity`, then asserts both operations complete and one row of each type exists. | **PASS — exact independent-connection PostgreSQL test passed on PostgreSQL 18.6 / PostGIS 3.6.4 (Actions run #19); global DB/Runtime gates remain open** | Preserve the passing existing test; do not add a duplicate. The row-10 workflow at `e006f0aade3b29498dadf449bdedc0cea025471f` remains unrelated to row 4. Global FK/trigger/unique-index and Runtime privilege gates remain open. |
| 5. Existing ProductRelationship edit vs ProductRelationship ENTITY Scope creation | Edit: endpoint revisions → endpoint identity set → ProductRelationship identity → final edit-draft Assignments. ENTITY Scope creation: ProductRelationship identity → existing Scope (if present) → scope-management Assignment. Both paths take the shared relationship identity before final Assignment authorization; Scope creation does not lock endpoint rows and edit does not lock CatalogScope. | **PASS — exact independent-connection PostgreSQL race passed on PostgreSQL 18.6 / PostGIS 3.6.4 (Actions run #22)** | Preserve `ProductRelationshipConcurrencyTests.test_relationship_edit_and_entity_scope_creation_serialize_on_relationship_identity`; it observed the Scope worker waiting on `catalog_productrelationship`, then verified both operations completed and exactly one ENTITY Scope plus one creation Audit/Outbox event existed. No duplicate test needed. Global DB/Runtime gates remain open. |
| 6. Scope creation vs Category Transfer changing Product.category | Category Transfer has schema/trigger foundations and synthetic verifier proof, but no Django SUBMIT/DECIDE/APPLY service exists. | **BLOCKED BY C8.2 INTEGRATION** | Do not fabricate a service-level test before the typed verifier adapter exists. After integration, test Category endpoints → Product → transfer aggregate → authority Assignment against Scope creation. |
| 7. Scope creation vs grant/revoke on the same existing Scope/authority Assignment | Existing-Scope lookup, grant and revoke share Scope-before-Assignment ordering. The exact revoke-wins schedule was exercised: an administrator revoked the lookup actor's `catalog.permission_manage` Assignment while the lookup waited on the existing Scope row. | **PASS — exact independent-connection PostgreSQL race passed on PostgreSQL 18.6 / PostGIS 3.6.4 (Actions run #24)** | Preserve `CatalogScopeAssignmentLockOrderTests.test_revoking_scope_management_authority_blocks_waiting_existing_scope_lookup`; it observed a real wait on `catalog_catalogscope`, then verified the waiting lookup raised `PermissionDenied`, the Assignment was inactive, and no Scope-created event was emitted. Global DB/Runtime gates remain open. |
| 8. Concurrent Scope creation for one target, different valid Actors, and revocation racing the loser | The winner held the target Category identity while the second authorized actor waited. A third authorized operation revoked the loser's GLOBAL `catalog.permission_manage` Assignment before the winner committed. | **PASS — exact independent-connection PostgreSQL race passed on PostgreSQL 18.6 / PostGIS 3.6.4 (Actions run #25)** | Preserve `CatalogScopeAssignmentLockOrderTests.test_scope_creation_loser_is_denied_after_authority_revocation`; it observed the loser waiting on `catalog_category`, then verified one Scope and one creation event, with the losing actor denied after revocation. The separate direct unique-index test remains the low-level uniqueness proof. Global DB/Runtime gates remain open. |
| 9. Multi-member publication groups supplied in opposite input orders | `catalog/services/publication.py`: group publication locks group → members by PK → requests by PK → revisions by model-priority/PK → dependent identities → permission Assignments. `catalog/test_publication.py::ProductRevisionPublicationLockOrderTests::test_publication_revision_row_locks_ignore_member_position_order` verifies revision lock order despite reversed member presentation/input order. | **CLOSED — structural ordering proof; no valid opposite-order shared-row schedule** | Preserve the existing reversed-member-order regression. No additional two-connection race is required for this row: distinct groups cannot share a ReviewRequest (OneToOne group membership) or its revision (one request per revision target); any shared Category identity rows are locked by ascending PK, and Product-family identities/ancestors are locked in Product → Model → Variant order with ascending PK. Therefore member input/position order cannot create an opposite-order wait cycle in this schedule. This is a structural proof, not a claim that all global FK/trigger waits are closed. |
| 10. Review decision, withdrawal, and publication-group creation around the same request/target | `catalog/test_review_workflow.py::CatalogReviewPublicationRaceConcurrencyTests` now covers three independent-connection PostgreSQL schedules: DECIDE-first/group-create-second; group-create-first/DECIDE-second; WITHDRAW-first/group-create-second. Each confirms a real ReviewRequest lock wait through `pg_stat_activity`, final request/decision/group/member state, worker termination, and paired Audit/Outbox identity/linkage. | **CLOSED — focused PostgreSQL race batch passed (3/3)** | Preserve the three tests. No duplicate row-10 test is justified absent a changed service contract or a reproduced defect. This closes only the specified same-ReviewRequest schedules; it does not close the global FK/trigger/unique-index graph or actual Runtime privilege gate. |
| 11. Media attach/remove and media-rights review with overlapping Asset/Derivative/Usage rows | The two valid same-Asset rights-review-vs-attach lock-winner orders were executed with independent PostgreSQL connections. Review-first allowed attach after READY/APPROVED; attach-first rejected attach while QUARANTINED/PENDING and then allowed review. Existing remove-vs-publication coverage remains preserved. | **PASS — both independent-connection PostgreSQL interleavings passed on PostgreSQL 18.6 / PostGIS 3.6.4 (Actions run #28)** | Preserve `CatalogMediaUsageLockOrderConcurrencyTests.test_rights_review_wins_then_waiting_media_attach_succeeds` and `test_media_attach_wins_then_waiting_rights_review_rejects_attach`; both observed real waits on `media_assets_mediaasset` and verified Asset/Rights state, Usage references, and expected Audit/Outbox effects. No invalid review-vs-removal success race was added. Global DB/Runtime gates remain open. |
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

1. Preserve the existing PASS evidence for rows 2, 4, 5, 7, 8, 10, and 11, plus the scoped structural closures for rows 1, 3, and 9. Do not repeat those tests or reviews without a relevant code/contract change.
2. Continue the global actual-schema reconciliation: FK/key-share and deferred checks, remaining trigger-acquired locks, unique-index waits, sequence behavior, and direct-DML dispositions. The new migration 0048 proof is supplemental evidence for the typed attribute-value trigger only; it does not close the remaining database graph.
3. Keep row 6 blocked until the typed Category Transfer verifier adapter exists.
4. Keep row 12 blocked until the actual Runtime identity and verifier integration exist.
5. Add only targeted independent-connection PostgreSQL schedules for concrete uncovered wait edges. Do not run the Full Suite; run the coherent Catalog/Measurement regression only at the appropriate milestone boundary.
6. Update this matrix, `CATALOG_LOCK_ORDER_RECONCILIATION_PLAN_V1.md`, `CATALOG_IMPLEMENTATION_STATUS.md`, and the root `CATALOG_MASTER_ROADMAP.md` after each coherent batch, recording exact tested commit and results.

## 6. Safety boundary

This report does not authorize verifier DDL, migration, role/grant changes, key/credential provisioning, Runtime configuration changes, production data operations, deployment, merge, or Feature Flag changes. Do not weaken owner-only guards or add ORM fallback writes to make tests pass.


## 7. Historical static reconciliation — rows 9 and 10 (2026-12-05)

**Historical snapshot only:** the interim PARTIAL/OPEN dispositions below were superseded by the completed row-10 implementation and the scoped row-9 closure recorded in §8 and the current matrix above. Do not use this section as the current execution status.

This addendum records a read-only source review of the current branch. No test, migration, SQL, or workflow was run for this review.

### Row 9 — publication-group member ordering

Current publish_catalog_publication_group() acquisition sequence is: (1) CatalogPublicationGroup; (2) CatalogPublicationGroupMember rows ordered by PK; (3) CatalogReviewRequest rows ordered by PK; (4) target revision rows ordered by closed _PUBLICATION_PRIORITY rank and revision PK; (5) Category and other dependent identity rows in their documented stable order; (6) publish permission Assignment rows. Presentation order is recovered only after lock acquisition by sorting members on (position, pk). Group creation also locks request rows by PK before creating group/member rows. The existing ProductRevisionPublicationLockOrderTests.test_publication_revision_row_locks_ignore_member_position_order verifies deterministic revision-lock ordering when the submitted/member order is reversed.

**Disposition:** source-level ordering is aligned and the existing test must be preserved. The test is not a two-connection proof. Keep row 9 PARTIAL until a concrete pair of valid concurrent groups with shared mutable rows is identified and either tested, or shown impossible/redundant under uniqueness and immutability constraints. Do not add a second test that merely reasserts the same sort order.

### Row 10 — review decision / withdrawal vs publication-group creation

For one revision ReviewRequest: decide_catalog_review() locks the request, validates status and reviewer separation, locks/re-resolves permission Assignments, then appends the decision, updates request status, and appends Audit/Outbox in one transaction. withdraw_catalog_review() locks the request, validates submitter and SUBMITTED/IN_REVIEW status, locks/re-resolves submit permission, then updates WITHDRAWN and appends Audit/Outbox in one transaction. create_catalog_publication_group() locks selected ReviewRequests in ascending PK order, requires action PUBLISH and status APPROVED, then locks dependent identities and publisher permissions before creating group/members and recording the event. publish_catalog_publication_group() locks group, members by PK, requests by PK, revisions by model-rank/PK, dependent identities, then publisher permissions; publication events are in the same transaction.

For the same ReviewRequest, decision/withdrawal and group creation serialize on the request row. Group creation accepts only APPROVED requests, while withdrawal accepts only SUBMITTED or IN_REVIEW; after the row lock is acquired, the loser must observe the committed status and either proceed or reject. Current review workflow tests cover isolated decisions/withdrawal and concurrent duplicate request insertion, but not the combined group-creation interleavings or their event atomicity.

**Disposition:** row 10 remains OPEN. Add deterministic independent-connection PostgreSQL coverage for DECIDE-vs-group-create and WITHDRAW-vs-group-create only where each operation can reach the same request row. Assert one legal terminal result, no duplicate group/member, and exactly the corresponding persisted Audit/Outbox effects. Do not add an artificial lifecycle-request race: Product identity lifecycle requests have a different target shape and are not publication-group members.

### Evidence boundary

These are static conclusions from current source and test inventory, not fresh runtime/concurrency test results. C8.1 remains OPEN / BLOCKING; actual non-owner Runtime privilege matrix, signed verifier integration, trigger/FK/unique-index wait graph, and remaining uncovered schedules are not closed by this review.


## 8. C8.1 row-10 PostgreSQL race tests — implemented and verified (2026-12-05)

**Code change:** catalog/test_review_workflow.py now contains CatalogReviewPublicationRaceConcurrencyTests with three PostgreSQL-only independent-connection schedules:

1. DECIDE obtains the ReviewRequest lock first; group creation demonstrably waits, then succeeds after approval.
2. Group creation obtains the lock first while the request is IN_REVIEW; it rejects, then the waiting decision approves.
3. WITHDRAW obtains the lock first; group creation demonstrably waits, then rejects the committed WITHDRAWN request.

The tests use separate worker connections, bounded lock_timeout, a test-only QuerySet wrapper that pauses only after the first worker has obtained the row lock, and pg_stat_activity to verify that the competing SQL statement actually waits on a PostgreSQL Lock for catalog_catalogreviewrequest. They assert final request/decision/group/member state, worker termination, and exact Audit/Outbox pairing through event UUID, payload.audit_event_id linkage, and payload references to the exact decision/request IDs. No production service, model, migration, SQL, grant, or event contract was changed.

**Validation status: PASS — focused PostgreSQL 18 execution.** GitHub Actions run [47545642030](https://github.com/reza-7367/pinmarket-product/actions/runs/47545642030) tested commit `e006f0aade3b29498dadf449bdedc0cea025471f` and executed the exact focused class `catalog.test_review_workflow.CatalogReviewPublicationRaceConcurrencyTests`: **3 tests, 3.608 seconds, OK**. All three schedules passed, including actual lock-wait observation and final Audit/Outbox assertions. Django system checks and `makemigrations --check --dry-run` also completed; the environment emitted the non-fatal `gis.W001` warning because GDAL was 3.8.4. The Full Catalog/Measurement regression step was skipped; no Full Suite was run.

**Row disposition:** row 9 remains CLOSED by scoped structural proof; row 10 is now CLOSED for the three specified same-ReviewRequest schedules based on the focused PostgreSQL 18 evidence. This does not close C8.1. Actual non-owner Runtime privileges, real-schema signed verifier integration, the global trigger/FK/unique-index wait graph, and remaining uncovered schedules remain outstanding. C8.2 remains blocked.

**Source commit:** 3bc0627820bf2815616d2fe8af434d7c4b63855f (final test-file commit; preceding same-file implementation commits: cbd75f1c879e793b12b22ced6a5de912c67e0433, 5e9266e853296c271be1c7fee980d7803094599c, 4695155f3e6341297f9fb00c4194acd488de6e79).


## 9. Row-10 PostgreSQL 18 verification update (2026-12-05)

The previously pending row-10 test batch has now passed. Workflow run [47545642030](https://github.com/reza-7367/pinmarket-product/actions/runs/47545642030) checked out `e006f0aade3b29498dadf449bdedc0cea025471f` and ran `catalog.test_review_workflow.CatalogReviewPublicationRaceConcurrencyTests` against PostgreSQL 18.6: **3/3 passed in 3.608 seconds**. The three passing tests are `test_decision_wins_then_waiting_group_creation_succeeds_atomically`, `test_group_creation_wins_then_waiting_decision_approves_after_rejection`, and `test_withdrawal_wins_then_waiting_group_creation_rejects_withdrawn_request`. The full Catalog/Measurement regression was skipped and no Full Suite was run. A non-fatal Django GIS warning reported GDAL 3.8.4 (upgrade to 3.9+ recommended for spatial-reference network/file blocking).

This closes row 10 only for the tested same-ReviewRequest schedules. C8.1 remains OPEN/BLOCKING because rows 1, 4, 5, 7, 8 and 11 remain partial/open, row 6 and row 12 remain blocked by Category Transfer/verifier/Runtime prerequisites, and the global database-level FK/deferred/trigger/unique-index wait graph and actual non-owner Runtime effective-grant proof remain outstanding. No production code, SQL, migration, grant, secret, deployment, or Feature Flag change was made for this verification update.

## 10. Row-1 endpoint revision lock-order reconciliation (2026-12-05)

A fresh read-only comparison of `catalog/services/relationships.py`, `catalog/services/publication.py`, and `catalog/services/lifecycle.py` found the same shared lock prefix for relationship revision creation and publication of pinned endpoint revisions:

1. Endpoint revision rows are locked in the same lexicographic key: typed level (`product`, `product_model`, `product_variant`), identity PK, revision PK. The relationship service's `_ENDPOINTS` owner-field names match publication's endpoint-spec level names.
2. Both paths then call `require_identity_set_effectively_active()`, whose `lock_identity_set()` locks Product → ProductModel → ProductVariant, each ordered by ascending PK, including ancestors.
3. Existing-relationship edits acquire the `ProductRelationship` identity only after that shared endpoint prefix; publication acquires the relationship owner identity after endpoint revisions and endpoint identities. The order is consistent.
4. New-relationship creation has no existing `ProductRelationship` row to lock before the endpoint prefix; it creates the relationship identity only after endpoint revisions and identities have been acquired. It therefore introduces no reverse lock edge for this schedule.
5. Publication's extra group/member/request and target-relationship-revision locks are not acquired by relationship creation, so they do not form a reverse edge in this pairwise service schedule.

**Disposition:** close row 1 at the application-service lock-order level by structural proof. Preserve `test_endpoint_revision_locks_match_publication_identity_order` and `test_relationship_edit_and_publication_do_not_invert_revision_identity_assignment`; do not add a duplicate new-relationship race test absent a code/contract change. This is not a database-wide proof: implicit FK key-share checks, trigger-acquired locks, deferred constraints and direct SQL remain in the global C8.1 audit. No tests, SQL, migrations, or workflows were run for this static reconciliation.

## 24. C8.1 row-4 source reconciliation — CategoryAttribute vs AttributeDefinition ENTITY Scope (2026-12-05)

**Correction to §2 row 4:** the current branch already contains an independent-connection PostgreSQL test; the earlier statement that no matching test was found was stale/incomplete. Preserve the existing test and do not add a duplicate.

Current source reviewed at branch HEAD `9c04b710a15c12c77a10ff53539e1375681d7520`:

- `catalog/services/revisions.py::create_category_attribute()` locks the CategoryRevision, then locks the AttributeDefinition identity, validates the pinned published AttributeDefinitionRevision, and only then calls `require_catalog_permission()` for final permission resolution. The CategoryAttribute row and its choice links are written after that authorization barrier.
- `catalog/services/authorization.py::get_or_create_catalog_scope()` first calls `_lock_scope_target_identity()`. For an AttributeDefinition this locks and re-reads the same AttributeDefinition identity. It then locks an existing Scope, if present, and evaluates the current scope-management authority; for a new Scope it evaluates authority before inserting the Scope. Thus the shared AttributeDefinition identity precedes the relevant Assignment authorization work in both service paths.
- CategoryAttribute creation does not acquire the CatalogScope row. Scope creation's additional Scope lock therefore does not create a reverse shared-row edge against CategoryAttribute creation. The paths serialize first on the AttributeDefinition identity.
- Existing test: `catalog/test_governance.py::CatalogAttributeScopeLockOrderTests::test_category_attribute_and_entity_scope_creation_serialize_on_definition_identity`. It uses separate worker connections, pauses CategoryAttribute creation after it has acquired CategoryRevision and AttributeDefinition, observes the competing ENTITY Scope worker waiting on `catalog_attributedefinition` through `pg_stat_activity`, then checks both workers complete and exactly one CategoryAttribute and one ENTITY Scope exist.

**Disposition: PARTIAL — test exists and source lock-prefix review is aligned; current-branch execution evidence has not been established in this reconciliation.** The test was present in the focused-test source snapshot `e006f0aade3b29498dadf449bdedc0cea025471f`, but that workflow ran only `CatalogReviewPublicationRaceConcurrencyTests`, not this row-4 test. Do not represent that run as row-4 validation. No new test is justified. Include the existing method in the next available focused PostgreSQL validation batch; the owner's standing delegation already authorizes this narrow test. No test was run here.

**Boundary:** this closes neither direct-SQL behavior nor FK key-share/deferred checks, trigger-acquired locks, unique-index waits, or the actual non-owner Runtime privilege matrix. Those remain global C8.1 gates. C8.1 remains OPEN / BLOCKING; C8.2 remains blocked. No application code, SQL, migration, role/grant, database, workflow, or Feature Flag was changed/run for this reconciliation.


## 25. C8.1 row-5 source reconciliation — ProductRelationship edit vs its ENTITY Scope creation (2026-12-05)

**Execution update — PASS:** the exact independent-connection race `ProductRelationshipConcurrencyTests.test_relationship_edit_and_entity_scope_creation_serialize_on_relationship_identity` passed in Actions run #22 on PostgreSQL 18.6 / PostGIS 3.6.4 (1 test, 2.595s). The Scope worker was observed waiting on the ProductRelationship identity; both operations completed and exactly one ENTITY Scope and one Scope-created Audit/Outbox event existed.

Current source reviewed at branch HEAD `fd7b02fb1dfd5cdbe0a945aa5835c3ad30e7902d`:

- Existing relationship edit (`catalog/services/relationships.py::create_product_relationship_revision()`, when `relationship_id` is supplied): unlocked permission preflight → endpoint revision locks in canonical typed-level/identity/revision order → endpoint identity-set locks → existing ProductRelationship identity `select_for_update()` → batched final `catalog.edit_draft` Assignment locks → revision insert.
- ProductRelationship ENTITY Scope creation (`catalog/services/authorization.py::get_or_create_catalog_scope()`): `_lock_scope_target_identity()` locks/re-reads the ProductRelationship row → existing CatalogScope row lock if present → scope-management authority Assignment check/lock; if no Scope exists, authority is checked before the Scope insert.
- Both paths therefore acquire the shared ProductRelationship identity before their final Assignment authorization work. The edit path's endpoint locks precede its relationship identity lock; Scope creation does not acquire endpoint rows, so this pairwise schedule has no reverse shared endpoint edge. Scope creation's Scope-row lock has no counterpart in relationship edit.
- Existing adjacent tests: `test_existing_relationship_edit_locks_identities_before_assignments` structurally asserts endpoint identity → relationship identity → permission batch; `test_relationship_entity_scope_grants_only_that_relationship` verifies entity-scope semantics; `test_existing_scope_lookup_locks_scope_before_actor_assignment` in governance tests covers Scope → Assignment ordering; `test_relationship_edit_and_publication_do_not_invert_revision_identity_assignment` covers a different edit/publication schedule.

**Disposition: PASS —** the exact two-connection PostgreSQL race passed in Actions run #22 (1 test, 2.595s). The test held the ProductRelationship identity in the edit transaction, observed ENTITY Scope creation waiting on `catalog_productrelationship`, then verified both operations completed and exactly one Scope plus one Scope-created Audit/Outbox event existed.

**Boundary:** this closes only the specified application-service schedule. FK/deferred/trigger/unique-index waits, direct SQL and actual non-owner Runtime effective grants remain global C8.1 gates. C8.1 remains OPEN / BLOCKING; C8.2 remains blocked.


## C8.1 row-7 source reconciliation — existing Scope vs grant/revoke authority (2026-12-05)

**Disposition: PASS —** `CatalogScopeAssignmentLockOrderTests.test_revoking_scope_management_authority_blocks_waiting_existing_scope_lookup` passed in Actions run #24 on PostgreSQL 18.6 / PostGIS 3.6.4 (1 test, 1.211s). The lookup was observed waiting on `catalog_catalogscope`; after revocation committed, it raised `PermissionDenied`, the Assignment was inactive, and no Scope-created event was recorded.

Read-only source comparison on the active branch:

- Existing Scope lookup in `get_or_create_catalog_scope()`: lock/re-read target identity chain → lock existing `CatalogScope` → resolve and lock the actor's narrowest active `catalog.permission_manage` Assignment. The authority check is performed after the Scope lock, so a caller waiting behind a grant/revoke does not rely on an earlier unlocked authority result.
- `grant_catalog_role()`: lock target Scope → lock/revalidate scope-management authority → lock any existing active target Assignment → insert the grant. This matches the Scope-before-Assignment prefix.
- `revoke_catalog_role()`: discover the target Assignment's `scope_id` without locking it → lock that Scope → lock authority candidates and target Assignment together in ascending Assignment PK order → reselect current authority → revoke. The unlocked `scope_id` read is discovery only; the later Scope and Assignment locks establish the mutation order.
- For grant/revoke operations on the same Scope, the Scope row is the shared serialization point. No reverse Scope/Assignment edge was found in these service paths. When a broader authority Assignment (for example, GLOBAL) is used to authorize a lookup on a narrower Scope, revocation may contend on that Assignment but the Scope lookup does not subsequently acquire the authority Scope row; no pairwise cycle was identified from this path.

Existing coverage:

- `CatalogScopeAssignmentLockOrderTests.test_existing_scope_lookup_locks_scope_before_actor_assignment` holds a grant transaction's Scope lock, verifies the existing-Scope lookup waits on a PostgreSQL lock, then confirms both operations finish and one active grant exists.
- `RevokeCatalogRoleLockOrderTests.test_self_revoke_of_lower_pk_assignment_does_not_deadlock` and `test_revoking_another_users_assignment_does_not_deadlock` cover revoke Assignment ordering, but neither combines revocation of the lookup actor's authority with a concurrent existing-Scope lookup.

**Executed test:** `CatalogScopeAssignmentLockOrderTests.test_revoking_scope_management_authority_blocks_waiting_existing_scope_lookup` passed in Actions run #24 (1 test, 1.211s). The lookup was observed waiting on `catalog_catalogscope`; after revocation committed, it raised `PermissionDenied`, the Assignment was inactive, no Scope-created event was appended, and both workers terminated.

**Execution:** the exact race passed on PostgreSQL 18.6 / PostGIS 3.6.4. No production service, model, migration, SQL, grant, or deployment change was made.

C8.1 remains OPEN / BLOCKING. This row does not close direct-SQL behavior, FK/deferred checks, trigger-acquired locks, unique-index waits, signed verifier integration, or the actual non-owner Runtime effective-grant matrix. C8.2 remains blocked.


## C8.1 row-8 source reconciliation — concurrent Scope creation and revocation of the loser (2026-12-05)

**Disposition: PASS —** `CatalogScopeAssignmentLockOrderTests.test_scope_creation_loser_is_denied_after_authority_revocation` passed in Actions run #25 on PostgreSQL 18.6 / PostGIS 3.6.4 (1 test, 2.069s). The losing actor was observed waiting on `catalog_category`; after the winner committed and the loser's authority was revoked, the loser was denied. Exactly one Scope and one creation event remained.

Read-only source/test review on the active branch:

- Service-level CATEGORY Scope creation first locks/re-reads the target Category through `_lock_scope_target_identity()`, then looks for and locks an existing Scope. If another actor has already created it, the caller must pass a fresh `catalog.permission_manage` check against that existing Scope before the service returns it.
- `test_concurrent_same_category_scope_creation_is_idempotent` already races two valid administrators through `get_or_create_catalog_scope()`; it asserts one creator, one existing-Scope result, the same Scope PK, and exactly one Scope row.
- `test_concurrent_category_scope_inserts_wait_then_unique_index_rejects_duplicate` separately proves that concurrent direct Scope inserts wait on the unique-index conflict and leave one row. It is a low-level uniqueness test, not the service-level two-actor authority race.
- Row 7's proposed revoke-vs-existing-Scope lookup covers an already-existing Scope. It does not cover the second actor losing a concurrent first-creation race and then attempting to use the winner's Scope.

**Executed test:** `CatalogScopeAssignmentLockOrderTests.test_scope_creation_loser_is_denied_after_authority_revocation` passed in Actions run #25 (1 test, 2.069s). It observed the loser waiting on `catalog_category`, then verified the winner created one Scope and one creation event while the loser was denied after its management Assignment was revoked.

The existing Category identity lock means the service-level loser waits on the target identity before reaching the unique Scope row; do not misdescribe this as a service worker waiting on the unique index. The direct-insert test remains the separate unique-index proof.

**Execution:** the exact combined service-level race passed on PostgreSQL 18.6 / PostGIS 3.6.4. The separate direct-insert test remains the low-level unique-index proof; no duplicate was added.

C8.1 remains OPEN / BLOCKING. This row does not close database-level FK/deferred/trigger waits, other unique-index conflicts, direct SQL, signed verifier integration, or the actual non-owner Runtime effective-grant matrix. C8.2 remains blocked.


## C8.1 row-11 source reconciliation — media attach/remove vs rights review (2026-12-05)

**Disposition: PASS —** both valid independent-connection interleavings passed in Actions run #28 on PostgreSQL 18.6 / PostGIS 3.6.4 (2 tests, 7.370s): rights-review-first permits attach after READY/APPROVED; attach-first rejects while QUARANTINED/PENDING, then review succeeds. Both tests observed real waits on `media_assets_mediaasset` and verified Usage references and expected Audit/Outbox effects.

Read-only source/test review on the active branch:

- `add_catalog_media_usage()`: locks owner revision → the actor's `catalog.media_manage` Assignment candidates → MediaAsset → MediaDerivative → inserts CatalogMediaUsage. It accepts only a READY asset with APPROVED rights and a CATALOG/BOTH usage scope; the derivative must belong to that Asset.
- `review_catalog_media_asset_rights()`: locks/rechecks `catalog.review` permission and then `catalog.media_manage` permission, then delegates to `_review_media_asset_rights()`, which locks the MediaAsset and transitions only QUARANTINED/PENDING assets to READY/APPROVED or REJECTED/REJECTED. It verifies the original and every derivative before recording the review event.
- Both attach and rights review acquire the shared `catalog.media_manage` authority before the shared MediaAsset row. Attach then locks the immutable derivative. No reverse shared Asset/Derivative lock prefix was found in these service paths.
- `remove_catalog_media_usage()`: locks owner revision → `catalog.media_manage` Assignment → CatalogMediaUsage row, then deletes the Usage. It does not explicitly lock the Asset or Derivative. The existing `CatalogMediaUsageLockOrderConcurrencyTests.test_media_removal_and_publication_do_not_invert_owner_assignment_locks` covers the distinct removal-vs-publication owner/Assignment schedule and asserts the removal is rejected after review freezes the owner while publication succeeds.
- A same-Asset rights-review-vs-removal schedule is not a valid pair of successful service operations: a removable Usage can only have been attached to a READY/APPROVED Asset, while rights review accepts only QUARANTINED/PENDING Assets. Do not add an artificial successful-operation race for those mutually exclusive states.

**Executed tests:** both `CatalogMediaUsageLockOrderConcurrencyTests.test_rights_review_wins_then_waiting_media_attach_succeeds` and `test_media_attach_wins_then_waiting_rights_review_rejects_attach` passed in Actions run #28 (2 tests, 7.370s). Both observed a real wait on `media_assets_mediaasset`. Review-first ended READY/APPROVED with one Usage referencing the exact Asset/Derivative; attach-first created no Usage while the Asset was QUARANTINED/PENDING, then rights review succeeded.

1. **Rights review wins:** hold the Asset lock in the review worker after it is acquired; start attach and confirm it waits on the Asset row. Release review; it commits READY/APPROVED, after which attach must succeed and create exactly one Usage referencing that Asset and its Derivative.
2. **Attach reaches Asset first:** hold the Asset lock in the attach worker; start rights review and confirm it waits. Release attach; because the Asset is still QUARANTINED/PENDING, attach must reject without creating Usage; review then succeeds and transitions the Asset to READY/APPROVED.

Assert final Asset status/rights status, Usage presence or absence, exact Asset/Derivative references, expected rights-review and Usage Audit/Outbox effects where applicable, real PostgreSQL lock waiting, worker termination, and no deadlock. Do not add another remove/publication test or an invalid review-vs-removal success schedule.

**Execution:** both valid same-Asset service interleavings passed on PostgreSQL 18.6 / PostGIS 3.6.4. The existing removal-vs-publication test remains preserved; no invalid review-vs-removal success race was added.

C8.1 remains OPEN / BLOCKING. This row does not close database-trigger/FK/unique-index waits, direct SQL, signed verifier integration, or the actual non-owner Runtime effective-grant matrix. C8.2 remains blocked.


## C8.1 rows 2–3 reconciliation — VariantPackage schedules (2026-12-05)

### Row 2 — VariantPackage creation vs Product-family publication

**Disposition: PRESENT — exact independent-connection PostgreSQL race test exists; fresh execution evidence on the current branch is pending.**

The current branch contains `catalog/test_publication.py::ProductRevisionPublicationLockOrderTests.test_concurrent_variant_package_creation_and_publication_do_not_invert_identity_assignment`. The test uses separate worker connections. It pauses publication after the Product → ProductModel → ProductVariant identity chain has been acquired, starts `create_variant_package()` for the same ProductVariant, observes the package creator waiting on a PostgreSQL Lock via `pg_stat_activity`, then releases publication and asserts both publication and package creation complete without either worker remaining alive. This is the exact row-2 schedule; do not add another test.

No test was executed in this review. The current session has no checked-out PostgreSQL runtime and no GitHub Actions workflow-dispatch capability. The next available PostgreSQL validation should invoke this exact method only, not the whole publication module.

### Row 3 — VariantPackageRevision creation vs ProductVariantRevision publication

**Disposition: CLOSED — no valid service-level opposite-order shared-row schedule was found; preserve the existing structural test.**

Source comparison:

- `create_variant_package_revision()` reads the pinned `ProductVariantRevision` without a row lock because it must already be PUBLISHED and is immutable. It then locks the Product → ProductModel → ProductVariant identity chain, locks the `VariantPackage` identity, re-reads and validates the pin/owner association, locks the final edit-draft Assignment authority, and locks the PackageType before inserting a new revision.
- ProductVariant publication locks its target DRAFT revision row(s) before the Product-family identity chain. The pinned PUBLISHED revision read by package-revision creation cannot be the target DRAFT revision being published: they are different immutable lifecycle states and rows. Creation therefore does not hold a lock on the revision row that publication needs.
- VariantPackageRevision publication locks its already-existing target revision row(s), then the same Product-family identity chain, then the VariantPackage owner identity, and only later publish permission Assignments. Package-revision creation takes the shared Product-family identity chain before VariantPackage identity and final Assignment authority, so the shared mutable identity/Assignment prefix is aligned. A newly inserted package revision cannot simultaneously be an approved publication-group member because its ReviewRequest/group membership can only exist after the row has been created and submitted through the review lifecycle.
- Publication does not lock PackageType in the reviewed validation path, so the PackageType lock acquired by revision creation has no reverse edge in this pairwise schedule.

The existing `catalog/test_variant_packages.py::VariantPackageTests.test_package_revision_locks_identity_and_package_before_permission` verifies that the pinned immutable ProductVariantRevision is not row-locked and that identity/package locks precede final permission. It is a structural ordering test, not a concurrency test; a new race test is not justified because the proposed opposite-order shared revision lock does not exist under the service preconditions above.

**Boundary:** row 3 is closed only for this application-service schedule. This does not prove implicit FK key-share/deferred waits, trigger-acquired locks, unique-index waits, direct SQL, or the actual non-owner Runtime privilege matrix. C8.1 remains OPEN / BLOCKING; C8.2 remains blocked. No application code or test was changed, and no test/workflow was run for this source review.


## 2026-12-05 — continuation checkpoint: test delegation and execution boundary

The active branch was rechecked at `d0fc2aec5c809a83a9dc2cb4736a2540029d1a44`. The exact row-2 test remains present as `catalog.test_publication.ProductRevisionPublicationLockOrderTests.test_concurrent_variant_package_creation_and_publication_do_not_invert_identity_assignment`; the exact row-4 test remains present as `catalog.test_governance.CatalogAttributeScopeLockOrderTests.test_category_attribute_and_entity_scope_creation_serialize_on_definition_identity`. Preserve both; do not add duplicates.

The owner has already delegated risk-based test selection and execution to ChatGPT: run the narrowest relevant test first, expand only when technically justified, and reserve Full Suite for a genuine last resort. Do not ask for separate authorization for each focused test. This standing delegation does not override environment limitations or authorize migrations, DDL, role/grant changes, deployment, or production operations.

This accurately described the earlier documentation-only checkpoint. It was superseded when the push-triggered PostgreSQL workflow was enabled and focused runs #18, #19, #22, #24, #25 and #28 completed; their evidence is recorded in the latest execution checkpoint below. The next executable batch, when a PostgreSQL runtime is available, is the exact row-2 method, followed by the existing row-4 method and then the specifically missing row-5/7/8/11 races according to the coverage matrix. Do not run a Full Suite merely to refresh documentation.

C8.1 remains OPEN / BLOCKING; rows 2, 4, 5, 7, 8 and 11 now have focused PostgreSQL execution evidence. Rows 6 and 12 remain blocked by their documented prerequisites, and the global database-level lock graph plus actual non-owner Runtime privilege proof remain unresolved. C8.2 remains blocked.


## 2026-12-05 — GitHub Actions focused PostgreSQL execution checkpoint

The existing `.github/workflows/catalog-postgres-tests.yml` was extended with a tightly scoped `push` trigger for branches matching `catalog-test-run/**`, filtered to changes to `.github/catalog-test-trigger.txt`. The existing manual `workflow_dispatch` interface remains available. The workflow change is committed on the active branch `feature/f1-provisioning-installer` at `c6a5e037d6d176c0eef844848cd11ced6c69fce8`. Tests were run on the isolated `catalog-test-run/c8-1` branch; no application source or test code was changed for this execution.

Focused results, both on PostgreSQL 18.6 / PostGIS 3.6.4:

- **Row 2 — PASS:** `ProductRevisionPublicationLockOrderTests.test_concurrent_variant_package_creation_and_publication_do_not_invert_identity_assignment`; 1 test, 2.435s, OK. GitHub Actions run #18: https://github.com/reza-7367/pinmarket-product/actions/runs/47551834691 (tested commit `1cbe528608b42a17722cc3d75efd8949cef4792e`). The test observed the real PostgreSQL lock wait and verified both worker operations completed.
- **Row 4 — PASS:** `CatalogAttributeScopeLockOrderTests.test_category_attribute_and_entity_scope_creation_serialize_on_definition_identity`; 1 test, 2.106s, OK. GitHub Actions run #19: https://github.com/reza-7367/pinmarket-product/actions/runs/47551964479 (tested commit `8fb856fc5a004cdb2790726894a9d5f56d00a7cd`). The test observed the real wait on `catalog_attributedefinition` and verified both operations completed with exactly one CategoryAttribute and one ENTITY Scope.
- Django system checks and `makemigrations --check --dry-run` passed in both runs. The only reported warning was the existing non-fatal `gis.W001` warning because the runner has GDAL 3.8.4; the workflow's PostGIS 3.6.4 requirement was met.
- Full Catalog/Measurement regression was intentionally skipped. No broad suite was run.

**Updated C8.1 disposition:** rows 2, 4, 5, 7, 8 and 11 now have focused PostgreSQL execution evidence. Rows 1, 3 and 9 remain closed by their scoped structural proofs; row 10 remains covered by its three passing PostgreSQL schedules. C8.1 nevertheless remains **OPEN / BLOCKING**: rows 6 and 12 are blocked by their documented prerequisites; the global database-level FK/key-share/deferred/trigger/unique-index wait graph, direct-DML dispositions, signed verifier integration and actual non-owner Runtime effective-grant proof remain unresolved. C8.2 remains blocked.

For future focused runs, change the test label(s) in `.github/catalog-test-trigger.txt` and push that change to a branch matching `catalog-test-run/**`. The workflow reads the label(s) from that file and executes only those tests. Do not use this trigger to run a Full Suite.



## 2026-12-05 — C8.1 focused PostgreSQL execution update (supersedes earlier source-only dispositions)

The scoped GitHub Actions trigger was corrected to read one test label per line without shell escape ambiguity. The active workflow now supports controlled pushes to `catalog-test-run/**` filtered to `.github/catalog-test-trigger.txt`; it retains `workflow_dispatch`. This branch/path combination is GitHub Actions' documented filter behavior. See https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#onpushpull_requestpull_request_targetpathspaths-ignore.

All tests below used PostgreSQL 18.6 / PostGIS 3.6.4. Django system checks and `makemigrations --check --dry-run` passed in each run. The only warning was non-fatal `gis.W001` for runner GDAL 3.8.4. Full Catalog/Measurement regression was intentionally skipped.

- **Row 5 — PASS:** `test_relationship_edit_and_entity_scope_creation_serialize_on_relationship_identity`; 1 test, 2.595s. Actions run #22: https://github.com/reza-7367/pinmarket-product/actions/runs/47552804587 (tested SHA `a08aeb28a88efebc155653288959cfca71e05fde`).
- **Row 7 — PASS:** `test_revoking_scope_management_authority_blocks_waiting_existing_scope_lookup`; 1 test, 1.211s. Actions run #24: https://github.com/reza-7367/pinmarket-product/actions/runs/47552891935 (tested SHA `4fc769404d34099cc2f30b27cfa934544174cc05`).
- **Row 8 — PASS:** `test_scope_creation_loser_is_denied_after_authority_revocation`; 1 test, 2.069s. Actions run #25: https://github.com/reza-7367/pinmarket-product/actions/runs/47553033469 (tested SHA `9ab3499b1933ad476edf96b37f48c3a3eb94b259`).
- **Row 11 — PASS:** `test_rights_review_wins_then_waiting_media_attach_succeeds` and `test_media_attach_wins_then_waiting_rights_review_rejects_attach`; 2 tests, 7.370s. Actions run #28: https://github.com/reza-7367/pinmarket-product/actions/runs/47553411070 (tested SHA `a356e18e7af243557612e78a4fb8ae3df3700699`).

The validated test code is now integrated into `feature/f1-provisioning-installer`. These are service-level schedule proofs only. C8.1 remains **OPEN / BLOCKING** until the global database-level wait graph, direct-DML dispositions, signed verifier integration and actual non-owner Runtime effective-grant proof are complete. Rows 6 and 12 remain blocked; C8.2 remains blocked.


## 9. Supplemental direct-DML trigger evidence — 2026-12-05

Catalog migration 0048 now explicitly locks CategoryRevision → ProductRevision → dependent Model/Variant revision in the typed attribute-value guard, matching the service/publication parent-first prefix. The focused independent-connection test `catalog.test_attribute_trigger_lock_order.CatalogAttributeTriggerLockOrderTests.test_direct_model_value_insert_obeys_publication_parent_to_child_lock_order` passed in Actions run [47561078279](https://github.com/reza-7367/pinmarket-product/actions/runs/47561078279), tested commit `816bb9c19f6ce6e858623a2ecc1fbae5a589350b` (PostgreSQL 18.6 / PostGIS 3.6.4; 1 test). The schedule covers MODEL-scope direct INSERT only; PRODUCT and VARIANT branches were source-reviewed but not separately scheduled. This supplemental proof does not alter the 12-row matrix and does not close the remaining trigger/FK/deferred/unique-index/sequence or actual Runtime privilege gates. C8.1 remains OPEN / BLOCKING.


## 10. Additional direct-DML trigger finding — AttributeValueChoice (2026-12-05)

A read-only source audit found that the AttributeValueChoice trigger pair remains outside the migration 0048 correction:

- Migration 0032's BEFORE INSERT cardinality trigger locks the referenced AttributeValue row `FOR UPDATE` before counting selected choices.
- Migration 0009's subsequent integrity trigger locks the value row together with its owner revision(s) using joined `FOR UPDATE OF` and then locks CategoryRevision `FOR SHARE`.
- PostgreSQL fires same-kind triggers alphabetically; the cardinality trigger sorts before the integrity trigger. The INSERT lock prefix is therefore value row → owner revision(s) → CategoryRevision.
- The supported `set_attribute_value_choices()` service path locks CategoryRevision → ProductRevision → dependent Model/Variant revision → permission Assignment → AttributeValue.

This creates a source-proven candidate wait cycle for direct DML against an existing value while the service path is updating selections. The integrity trigger's DELETE branch also has the joined value/owner locking pattern. This is not a reproduced PostgreSQL deadlock.

**Prior test boundary:** Actions run #32 tests direct MODEL-scope INSERT into `ProductModelAttributeValue`; it does not exercise `AttributeValueChoice`. No existing PASS row or test is being reopened or duplicated.

**Required next focused batch:** a forward-only migration after 0048 must redefine both `catalog_attribute_value_choice_cardinality_guard_fn()` and `catalog_attribute_value_choice_integrity_guard_fn()` to acquire CategoryRevision → ProductRevision → dependent owner revision → AttributeValue, with parent-pin revalidation. Add one independent-connection PostgreSQL 18 schedule for MODEL-scope direct INSERT into AttributeValueChoice; source-review PRODUCT, VARIANT, and DELETE branches. No code/test was changed or run during this read-only audit.

The existing 12-row matrix remains unchanged. This is an additional direct-DML blocker outside the service-level row schedules. C8.1 remains **OPEN / BLOCKING**; C8.2 remains blocked.


### 10.1. Correction and focused proof — 2026-12-05

The AttributeValueChoice trigger inversion described above was corrected by migration 0049, which redefines both the cardinality and integrity trigger functions to lock/revalidate CategoryRevision → ProductRevision → dependent Model/Variant revision → AttributeValue. The cardinality trigger no longer locks the value row first. Existing choice validation and trigger attachments are retained.

**PASS:** `catalog.test_attribute_trigger_lock_order.CatalogAttributeTriggerLockOrderTests.test_direct_model_choice_insert_obeys_parent_first_lock_order` — GitHub Actions run [#33](https://github.com/reza-7367/pinmarket-product/actions/runs/47562430745), tested isolated commit `b8612055aaec9b1ddf7fed9a42b408d5801f6904`; PostgreSQL 18.6 / PostGIS 3.6.4; **1 test, 4.256s, OK**. Django checks and `makemigrations --check --dry-run` passed; non-fatal GDAL 3.8.4 `gis.W001` remained. Full Catalog/Measurement regression and Full Suite were skipped.

The exact migration/test blobs from the tested commit (`256809c6c775c0377ac81cae87f8a7100ee38cdd`, `def96b12ca7d9c02c643c0ee3b9d608e30383c79`) are integrated unchanged into `feature/f1-provisioning-installer`. Only MODEL-scope direct INSERT was executed; PRODUCT, VARIANT, and DELETE branches were source-reviewed. This closes this trigger finding at the focused tested scope, not the global C8.1 gate. The existing 12-row schedule matrix is unchanged. Other implicit FK/key-share/deferred/unique-index/sequence and actual Runtime privilege gates remain open. C8.1 remains **OPEN / BLOCKING**; C8.2 remains blocked.


## 11. Final C8.1 gate disposition — 2026-12-05 (authoritative)

**NO-GO: C8.1 remains OPEN / BLOCKING; C8.2 remains blocked.** This section supersedes any earlier suggestion in this report that the focused schedule matrix alone could be sufficient for C8.1 acceptance.

The 12-row application/service schedule matrix retains its recorded PASS and scoped structural closures. Supplemental migrations 0048 and 0049 each have one passing MODEL direct-INSERT schedule. Those results are preserved; no completed schedule should be rerun absent a relevant code/schema change.

The remaining failure to meet C8.1 is outside the already-tested matrix:

- The historical PostgreSQL inventory (171 deferred Catalog/Measurement FKs, 134 unique/primary indexes, 45 partial unique indexes, 123 non-internal triggers and 74 sequences) was generated from a disposable migrated schema at an earlier checkpoint. It must be refreshed after migrations 0048/0049 and does not establish actual target Runtime grants.
- Complete FK/key-share, deferred-constraint commit-time, unique-index, trigger and sequence wait-for reconciliation is not proven.
- PRODUCT/VARIANT/DELETE branches of the AttributeValueChoice trigger change were source-reviewed only; the MODEL direct-INSERT schedule is not a global trigger proof.
- Complete per-object Runtime DML/DDL/EXECUTE dispositions and ordinary application workflow compatibility under the final Runtime grant model are not proven.
- Actual-schema verifier operations 1 and 4/5, owner/migrator bootstrap acceptance, and positive/negative tests under the intended non-owner Runtime login remain open. Rows 6 and 12 therefore remain blocked.

Use `docs/reports/CATALOG_C8_1_FINAL_GATE_DISPOSITION_2026-12-05.md` as the definitive exit-criteria matrix and bounded closure plan. Do not start C8.2 until all C8.1 criteria are evidenced and formally accepted.


## 2026-12-06 — Post-0050 C8.1 evidence reconciliation

**Repository-derived inventory through Catalog 0050: PASS in disposable PostgreSQL CI only. C8.1 remains OPEN / BLOCKING — NO-GO; C8.2 remains blocked.** See `docs/reports/CATALOG_C8_1_POST_0050_EVIDENCE_2026-12-06.md`.

The PostgreSQL 18.6 / PostGIS 3.6.4 inventory workflow [47568479854](https://github.com/reza-7367/pinmarket-product/actions/runs/47568479854), artifact `15952798672`, applied Catalog migrations 0001–0050 and Measurement 0001–0004 from an empty disposable database. Its manifest identifies migration snapshot `697fba3b74f327975cf08e0a636302e10a5e3ece`. It captured read-only inventories under Runtime, Migrator, Owner, and Verifier identities. This supersedes the prior post-0049 checkpoint only for migration-application/inventory-capture freshness; post-0049 counts are not silently restated as newly recalculated post-0050 counts.

The synthetic Runtime can CONNECT and has schema USAGE but has no effective table DML/SELECT or sequence privileges in this harness. The function ACL capture includes PUBLIC EXECUTE; this is not a Runtime-specific grant nor proof of a fixed verifier allowlist. These synthetic grants do not prove actual target Runtime identity or successful ordinary Django workflows. No production role/grant/key/database was accessed or changed.

Migration 0050 and its focused trigger lock-order test are recorded separately: [run 47568137455](https://github.com/reza-7367/pinmarket-product/actions/runs/47568137455), 1 test, OK. Five partial-unique concurrency tests passed in [run 47568363254](https://github.com/reza-7367/pinmarket-product/actions/runs/47568363254), 5 tests, OK. Both test runs used isolated disposable branches based on the active-branch code, not the active branch itself. Preserve this scope distinction.

**Next authorized action:** use the captured post-0050 artifact and migration source to complete concrete FK/key-share/deferred/unique-index/trigger/sequence wait reconciliation and per-object privilege classification. Keep C8.2 blocked; do not broaden Runtime grants to make the synthetic harness pass.


## 2026-12-06 — Post-0050 filtered object counts and first FK graph pass

The Runtime inventory artifact was parsed by object scope. Catalog + Measurement totals through migration 0050 are: **49 tables; 171 validated DEFERRABLE INITIALLY DEFERRED FKs (all NO ACTION on UPDATE/DELETE); 134 unique/primary/exclusion indexes (45 partial unique); 648 constraints; 123 enabled non-internal triggers (117 on Catalog tables, 6 on Measurement tables); 88 distinct attached Catalog/Measurement trigger functions; 49 sequences; and 93 Catalog/Measurement routines with effective EXECUTE under the synthetic Runtime identity, all SECURITY INVOKER.** Whole-public-schema totals must remain separate (216 FKs, 191 unique/primary/exclusion indexes with 47 partial, 993 constraints, 126 triggers, 79 sequences, 872 PUBLIC EXECUTE ACL entries).

A source/target FK graph over the 171 Catalog/Measurement-source edges has 11 non-trivial strongly connected components, including the identity↔revision pairs for Category, Product, Model, Variant, AttributeDefinition, AttributeChoice, Brand, ProductRelationship, VariantPackage and MeasurementUnit, plus GTINAssignment↔GTINChangeRequest. CategoryRevision parent and GTINAssignment supersedes each add a self-reference. These are referential-dependency SCCs, not proof of deadlock cycles; all 171 constraints are initially deferred, so commit-time key-share/constraint-trigger timing must be analyzed explicitly.

Two inbound cross-domain FKs from Commerce tables into Catalog identities are present and must not be omitted: commerce_commercialpackage.variant_package_id → catalog_variantpackage.id and commerce_storeproduct.product_variant_id → catalog_productvariant.id (both deferred, NO ACTION). The full graph findings and bounded next analysis are recorded in docs/reports/CATALOG_C8_1_POST_0050_LOCK_GRAPH_INVENTORY_2026-12-06.md.

The 93 Catalog/Measurement routines are effectively executable by synthetic Runtime because of PUBLIC EXECUTE ACLs; this is not an explicit Runtime grant or fixed Verifier allowlist. 88 are trigger functions; the remaining helper functions need separate classification. Runtime still has no effective table or sequence privileges in the harness, so positive ordinary Django workflow compatibility is unproven. Do not treat this as a deployable grant model.

No new concurrency test was run in this structural pass. C8.1 remains OPEN / BLOCKING — NO-GO; C8.2 remains blocked.