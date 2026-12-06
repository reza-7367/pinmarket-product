# PinMarket — Catalog Lock-Order Reconciliation Plan v1

**Status:** Proposed remediation and verification plan; not implementation authorization  
**Branch:** `architecture/reconciliation-v3.2`  
**Date:** 2026-11-22  
**Inputs:** `CATALOG_SCOPE_CREATE_OPERATION_V1.md`, current Catalog service source audit, and `POSTGRES_PRIVILEGED_WRITE_BOUNDARY_DECISION_v2.md`

**Active-branch reconciliation note (2026-12-05):** The branch/date/status fields above identify this document's original design baseline, not the current execution state. The active branch is `feature/f1-provisioning-installer`. C8.1 service-level schedules now have passing/structural evidence consolidated in `../reports/CATALOG_LOCK_ORDER_SCHEDULE_COVERAGE_2026-12-05.md`; C8.1 remains OPEN / BLOCKING on actual-schema implicit waits and effective non-owner Runtime privileges. Preserve existing passing tests and do not repeat them. The next work is read-only reconciliation of FK/key-share/deferred/trigger/unique-index/sequence edges and the Runtime privilege matrix. C8.2 remains downstream and blocked.

## 1. Decision

The current Catalog service layer does not yet have one coherent lock protocol. Source review found multiple opposite acquisition orders involving CatalogRoleAssignment, revision rows, Product-family identities, AttributeDefinition, and ProductRelationship.

**Operations 4/5 (CATEGORY_SCOPE_CREATE / ENTITY_SCOPE_CREATE) remain blocked.** Do not write verifier DDL, migration, Runtime adapter, or role grants until the conflicting service paths are normalized and independent-connection PostgreSQL tests pass.

This plan is a design artifact only. It does not authorize code changes, migrations, database changes, credentials, signing keys, merge, or deployment.

## 2. Lock protocol to converge on

The protocol must be expressed as an acyclic partial order over shared row classes, not as an inaccurate claim that every service takes every lock.

### 2.1 Domain identity and revision rows

- Category-sensitive operations acquire all affected Category identity rows in ascending PK order before Product-family identity rows.
- Product-family identity order is Product → ProductModel → ProductVariant → VariantPackage, each class in ascending PK order.
- When an operation must lock existing revision rows and their owner identities, revision rows are acquired before owner identities. Revision rows across a set are sorted by a single closed model-rank then PK order, not request/member input order.
- A writer that only creates a new revision may lock the owner identity before inserting that new row, but it must not acquire an existing revision lock after an identity lock if another workflow acquires that same existing revision before the identity.
- Parent IDs may be discovered optimistically before locking. After locks are acquired, re-read every FK and category association; if any parent changed, abort and retry from the beginning. Never acquire a newly discovered earlier-order Category lock while holding Product/child locks.

### 2.2 Scope and governance rows

- Scope creation: target identity chain → matching existing Scope (if any) → selected authority Assignment → insert if absent → Audit/Outbox/outcome.
- Grant/revoke: Scope → authority Assignment → target Assignment(s), with deterministic ordering when more than one Assignment is locked.
- Final permission authorization must be re-evaluated while the selected Assignment is locked and after all earlier domain locks. A non-locking preflight check may reject obviously unauthorized requests early, but it is not the final authorization decision.
- No service may lock an Assignment and then wait for a domain identity/revision/Scope row that another path holds before waiting for that same Assignment.

### 2.3 Review, publication, transfer, and media aggregates

- Preserve the existing per-operation aggregate prefixes only where they do not create a cycle with shared domain rows. Publication member/endpoint revision acquisition must use the same global revision sort; request/member presentation order must not determine lock order.
- ReviewRequest, PublicationGroup, PublicationGroupMember, transfer aggregate, media usage, MediaAsset, and MediaDerivative locks must be documented in each workflow's complete sequence. A workflow may acquire an aggregate before or after domain rows only if no reverse path can acquire the same aggregate while holding a later shared row.
- Category Transfer keeps sorted Category endpoints before Product and transfer aggregate. Its authority Assignment remains after the domain/aggregate locks.
- Media attach retains owner revision → final Assignment authorization → Asset → Derivative unless the complete media-rights workflow proves a different shared-row edge is necessary.

## 3. Required source corrections (path by path)

These are proposed changes; no code has been changed.

| Service | Current conflict | Required direction |
|---|---|---|
| `relationships.create_product_relationship_revision()` | Locks edit-draft Assignment before endpoint revisions/identities; existing-relationship edits then lock ProductRelationship | Optional unlocked preflight → lock endpoint revisions in the global revision order → lock Product-family identity chains → lock existing ProductRelationship identity → final locked permission check(s) → write revision. For new relationships, create the new aggregate only after final authorization or within the same rollback-safe transaction. |
| `variant_packages.create_variant_package()` | Locks Assignment before Product-family identity chain | Optional unlocked preflight → lock/re-read Product → Model → Variant chain → final locked permission check → create VariantPackage. |
| `variant_packages.create_variant_package_revision()` | Locks identity/package before existing ProductVariantRevision, opposite publication | Discover IDs → lock ProductVariantRevision first → lock/re-read Product → Model → Variant chain → lock VariantPackage → final locked permission check → lock PackageType if required → insert revision. Revalidate package/variant/revision ownership after locks. |
| `revisions.create_category_attribute()` | CategoryRevision → Assignment → AttributeDefinition | Lock CategoryRevision and AttributeDefinition in the agreed revision/identity phase → final locked permission check → validate and create CategoryAttribute/choices. Revalidate the pinned AttributeDefinitionRevision after locks. |
| `get_or_create_catalog_scope()` | Uses caller-supplied possibly stale model instance; no target-chain lock/re-read; missing-scope branch locks authority before insert | Resolve exact target map → discover parent IDs → acquire Category/Product-family/target identity locks in protocol order → re-read target and FK chain → lock existing Scope → select and lock deterministic authority Assignment → create-or-return → append v2 event only on actual creation. |
| `publication.publish_catalog_publication_group()` | Member iteration order controls revision lock order | Lock Group/Members/Requests in documented stable order, collect all revision refs, lock all revisions in the global revision sort, then Category identities, then dependent identities, then final permission Assignments. Revalidate member/request/revision pins after locking. |
| `authorization.has_catalog_permission()` and `_catalog_scope_authority()` | Joined authorization query uses `select_for_update()` without explicit lock target | Inspect generated PostgreSQL SQL. Prefer explicit `of=("self",)` for Assignment-only locking, and lock Scope rows separately in the documented position. Do not accidentally lock joined Scope/Role/Permission rows as a side effect of permission evaluation. Verify supported Django/PostgreSQL behavior with query-level tests. |

## 4. Lock SQL and database-level audit

Before declaring the graph closed:

1. Capture generated SQL for every locking QuerySet, including `select_related`, filters/annotations across relations, `values_list`, and `select_for_update(of=...)`.
2. Inspect FK checks, unique-index conflicts, triggers, row-level security policies, SECURITY DEFINER routines, and implicit locks. Application source order alone is insufficient.
3. Inspect every direct ORM/SQL writer, management command, migration trigger, and test helper that touches the same protected rows. A service-only audit cannot establish the database-wide order.
4. Verify that target discovery reads do not retain stale model instances after locks; use freshly re-read locked rows for all authorization and writes.
5. Confirm that unique-conflict retry paths release/rollback to a savepoint before re-reading the winning Scope and revalidating the losing command's own authority.

## 5. Required PostgreSQL two-connection schedules

Each schedule must use two independent database connections, deterministic barriers, bounded lock timeouts, and assertions on final state and Audit/Outbox atomicity. The tests must fail if a deadlock occurs; a retry is acceptable only if it restarts the complete lock protocol and authorization decision.

1. Relationship revision creation vs publication of a pinned endpoint revision, for both new and existing ProductRelationship.
2. VariantPackage creation vs publication/lifecycle mutation of its Product-family identity chain.
3. VariantPackageRevision creation vs publication of its ProductVariantRevision.
4. CategoryAttribute creation vs AttributeDefinition ENTITY Scope creation.
5. Existing ProductRelationship edit vs ProductRelationship ENTITY Scope creation.
6. Scope creation vs Category Transfer changing Product.category_id.
7. Scope creation vs grant and revoke on the same existing Scope/authority Assignment.
8. Two concurrent Scope creates for the same target, including different valid Actors and revocation racing the losing command.
9. Multi-member publication groups supplied in opposite input orders, with overlapping endpoint revisions.
10. Review decision, withdrawal, and publication group creation around the same request/target.
11. Media attach/remove and media-rights review where Asset/Derivative/Usage rows overlap.
12. Every schedule under the actual least-privilege Runtime identity once verifier integration exists; synthetic roles/tables are not sufficient.

Assertions: no unauthorized mutation; no duplicate Scope/event; no partial Audit/Outbox; no stale authority acceptance; no invalid current-revision pointer; exact durable command outcome; no deadlock or bounded retry exhaustion.

## 6. Implementation sequence and gates

1. Complete a full lock inventory including implicit SQL/trigger/FK locks.
2. Agree on the partial-order graph and stable sort keys for revision, identity, Scope, Assignment, and aggregate rows.
3. Correct the five currently observed inversion families and publication's revision ordering in a separate reviewed code batch.
4. Add targeted PostgreSQL two-connection tests for every inversion before running the focused Catalog regression.
5. Run full Catalog + Measurement PostgreSQL regression once the coherent batch is complete.
6. Re-audit the source and database SQL after the corrections; update the Scope-create contract only with proven lock semantics.
7. Only then proceed to disposable actual-schema verifier DDL and real Runtime-login tests. Production rollout remains a separate explicit approval.

## 7. Evidence boundaries

The 2026-11-22 source audit found the inversion families listed above, but did not execute concurrency schedules. The successful prior 322-test Catalog/Measurement run validates the earlier tested commit only; it does not validate this docs-only audit commit or prove the newly identified interleavings safe. A missing CI status on a docs-only commit is not a passing check.


## 8. Cross-domain lock-graph extension — GTIN and Measurement (2026-11-22)

The original five inversion families were not the complete graph. The audit was extended to `catalog/services/gtin.py` and `measurement/services.py` and found two additional confirmed inversions.

### 8.1 GTIN current-assignment vs permission ordering

- `request_gtin_revocation()`, `request_gtin_reassignment()`, and `request_gtin_correction()` currently lock `GTINCurrentAssignment` before locking the CatalogRoleAssignment used for authorization.
- `approve_gtin_change_request()` locks the request, then Catalog permission Assignment row(s), then the corresponding `GTINCurrentAssignment` row(s).
- A request writer can therefore hold a current-assignment row while waiting for an Assignment that an approval transaction holds while waiting for that same current-assignment row.
- `request_gtin_reassignment()` also locks the current assignment before the target `VariantPackageRevision`, while the target revision is a publication-controlled revision row.

**Required direction:** read current pointers without locking for preflight; lock all relevant package revision rows in stable PK order; lock all affected Product-family identity chains in the lifecycle order; perform final permission checks under Assignment locks in a deterministic order; only then lock the GTINCurrentAssignment rows in stable PK order and revalidate the prior/current/target mapping. Use `select_for_update(of=("self",))` for joined current-assignment reads. Approval/rejection must use the same revision → identity → Assignment → current-row order for the revisions it authorizes. For approval of multiple current rows, collect all candidates and lock them in one stable-PK query rather than semantic-order individual queries.

Add two-connection PostgreSQL schedules for revoke-vs-approve, reassign-vs-approve, correction-vs-approve, reversed source/target reassignments, and concurrent requests that overlap current rows. Assert no deadlock, no stale approval, no duplicate current pointer, and immutable assignment history.

### 8.2 MeasurementUnit revision vs identity ordering

- `measurement.services.publish_measurement_unit_revision()` locks MeasurementUnitRevision first, then MeasurementUnit identity.
- `catalog.services.revisions.create_attribute_definition_revision()` currently locks MeasurementUnit identity first, then the current MeasurementUnitRevision.
- This is a direct revision ↔ identity inversion when an attribute revision pins the same unit revision being published.

**Required direction:** read the current revision ID without a lock; lock the exact MeasurementUnitRevision first; then lock MeasurementUnit identity; revalidate that the unit remains active and its current pointer still equals the locked revision. If it changed, abort and require a full retry. Do not use a joined `select_for_update()` across the nullable current-revision FK.

Add a two-connection PostgreSQL schedule for AttributeDefinitionRevision creation vs MeasurementUnitRevision publication and assert that one waits/serializes without deadlock and pins only the post-lock current revision.

### 8.3 Revised gate

The lock protocol is not closed after the initial six service corrections. The GTIN and Measurement paths above must be normalized and tested, followed by a fresh whole-tree search for every `select_for_update`, generated SQL inspection, and a complete cross-app wait-for graph. The phrase “five inversion families” in earlier audit text refers only to the initial Catalog-local findings, not the complete current audit.


## 9. Correction batches and verification (2026-11-22)

### Batch A — Catalog-local corrections

- Commit: `6f0f9c53d49005a26e1e2f23df2de2ba4f167e08`.
- Full PostgreSQL workflow run #111: **SUCCESS** — [run 44991593868](https://github.com/reza-bagheri66/PM/actions/runs/44991593868).
- `python manage.py check` and `makemigrations --check --dry-run` passed; full `catalog measurement` regression passed. Targeted step was skipped by workflow condition; do not describe it as a separate targeted run.
- The batch covers relationship permission revalidation after domain locks, VariantPackage identity-before-assignment, VariantPackageRevision revision-before-identity, CategoryAttribute identity-before-assignment, and Assignment-only row locking in joined authorization queries.

### Batch B — GTIN and Measurement corrections

- Commit: `be926438faa75386bb3312a4a36027e5396a5b49`.
- GTIN request and review paths now acquire package revision rows in stable PK order, then Product → Model → Variant identity chains, then final permission Assignment locks, and only then current-assignment rows. Current-pointer candidate rows in approval are acquired in one stable-PK query. Preflight checks are unlocked and repeated under locks; current source mapping is revalidated.
- Measurement-pinned AttributeDefinitionRevision creation now locks the exact MeasurementUnitRevision before the MeasurementUnit identity, then verifies the current pointer did not move. It does not lock through the nullable joined FK.
- Added service-order regression tests for GTIN revoke/approval and Measurement revision pinning; removed a redundant duplicate package-revision ownership check.
- Full PostgreSQL workflow run #112 is **in progress** for this commit: [run 44992379624](https://github.com/reza-bagheri66/PM/actions/runs/44992379624). No success is claimed until it completes.

These batches do not close the entire graph. Independent-connection schedules for the newly corrected paths and the remaining publication/member revision-order issues are still required. No migration, production database, verifier DDL, runtime role, credential, merge, or deployment was changed.


## 10. Relationship endpoint revision sort-key alignment (2026-11-22)

A further source comparison found that publication and relationship-revision creation both locked endpoint revisions before identities, but did not use the same sort key:

- Publication `_validate_dependencies()` sorts endpoint specs by `(level, identity_id, revision_id)`.
- Relationship creation previously sorted by `(level, revision_id)`.

Because revision PK order is not guaranteed to follow identity PK order, two operations touching the same pair of endpoint revisions could acquire them in opposite orders. This is a real ordering mismatch even though both paths have the same broad “revision before identity” phase.

**Correction committed:** `2e6c4784e9b61b8f59937cbbdfa600836d17551c` now sorts relationship endpoint revision locks using the exact publication key `(level, identity_id, revision_id)`. A regression test intentionally creates Product identities in ascending order but their revisions in reverse order and asserts the service locks revisions in publication-compatible order.

Full PostgreSQL workflow #113 is queued for this commit: [run 44992630661](https://github.com/reza-bagheri66/PM/actions/runs/44992630661). The ordering correction remains unvalidated until the run completes.


## 11. Publication owner-identity locks before permission Assignment (2026-11-22)

A further critical inversion was found in `publication._validate_dependencies()`: before this correction it locked Product/Model/Variant identities and relationship endpoints, but did not lock the owner identity rows for AttributeDefinitionRevision, AttributeChoiceRevision, BrandRevision, VariantPackageRevision, or ProductRelationshipRevision. Publication then locked `CatalogRoleAssignment` permissions and only later updated each owner’s `current_published_revision_id`. The corresponding edit services lock those owner identities before Assignment authorization, creating owner-identity ↔ Assignment cycles.

**Correction committed:** `56ea764a8e800bb6d9f47fd600ed28016e5214e8` adds pre-permission owner locks in stable model-rank/PK order for AttributeDefinition, AttributeChoice, Brand, VariantPackage, and ProductRelationship. VariantPackage publication also locks its Product → Model → Variant parent identity chain first. The existing Category identity prelock and Product-family identity chain remain ahead of these owner locks. All such locks are acquired before publish-permission Assignment locks.

A regression test asserts Brand identity locking precedes publication permission checks. Full PostgreSQL run #114 is pending for this commit: [run 44992829519](https://github.com/reza-bagheri66/PM/actions/runs/44992829519). Run #113 was cancelled when the newer full-regression commit superseded its queued run; its changes are included in the #114 tested head.

The global graph remains open pending Batch B (#112) and #114 results, independent-connection schedules for these owner/assignment races, and a final whole-tree implicit-lock audit.


## 12. Attribute-value choice lock order (2026-11-22)

A further Catalog-local inversion was found between the two attribute-value mutation services:

- `set_attribute_value()` locks the owner revision, then its permission Assignment, then the value row.
- `set_attribute_value_choices()` previously locked the value row first and only then acquired the owner revision's permission Assignment.

A value-choice update could therefore hold the value row while waiting for an Assignment that a scalar-value update held while waiting for that same value row.

**Correction committed:** `f06a0cf14f16032659cd7e5b21204cdc0f0faff4` now reads the value's owner FK without a lock, locks the owner revision, performs final permission authorization, locks/re-reads the value row, and verifies its owner FK still matches. A service-order regression test asserts owner revision → permission → value row.

Full PostgreSQL run #115 is queued for this commit: [run 44993019706](https://github.com/reza-bagheri66/PM/actions/runs/44993019706). This remains unvalidated until CI completes.


## 13. Catalog media removal and database-trigger owner lock (2026-11-22)

The database-level audit of migration `0030_catalog_media_usage.py` found that the `CatalogMediaUsage` DELETE trigger executes `SELECT ... FOR UPDATE` on its owner revision. Before correction, `remove_catalog_media_usage()` locked the usage row, then the permission Assignment, and only during DELETE did the trigger attempt to lock the owner revision. Publication locks owner revision before Assignment. This creates the cycle usage → Assignment → owner revision versus owner revision → Assignment.

**Correction committed:** `2c886f5da8b0d0710d12f3f5a144b4f9d2f5a314` now discovers the owner FK without locking, locks the owner revision, performs final permission authorization, then locks/re-reads the usage row and verifies ownership before deleting. This matches attach/publication order and makes the trigger's owner lock re-entrant. A service-order test asserts owner revision → permission → usage row.

Full PostgreSQL run #116 is pending for this commit: [run 44993209370](https://github.com/reza-bagheri66/PM/actions/runs/44993209370).

## 14. Current verification state

- Batch A / Catalog-local first corrections: run #111 **SUCCESS** (`44991593868`).
- Batch B / GTIN + Measurement: run #112 **SUCCESS** (`44992379624`).
- Relationship endpoint sort-key alignment, publication owner identity locking, and attribute-value choice lock correction are all included in commit `f06a0cf14f16032659cd7e5b21204cdc0f0faff4`; run #115 is **IN PROGRESS** (`44993019706`). Standalone queued runs #113 and #114 were cancelled when superseded; their changes are covered by #115's combined head.
- Media removal trigger-order correction is in commit `2c886f5da8b0d0710d12f3f5a144b4f9d2f5a314`; run #116 is **PENDING** (`44993209370`).

No independent-connection PostgreSQL deadlock schedule has yet been run for every newly identified race. Full regression is necessary but does not replace those concurrency proofs. Operations 4/5 remain blocked until the remaining source/DB lock inventory and explicit race schedules are closed.


## 15. Residual database-trigger lock order vs direct Runtime DML

The service-level corrections above establish a consistent order for the normal Django service paths. They do **not** prove that arbitrary direct SQL writes under the future Runtime database identity follow that order. A separate trigger/privilege boundary remains open:

| Database trigger | Lock behavior | Service-path alignment / residual |
|---|---|---|
| `catalog_media_usage` DELETE guard (`0030`) | The row-level DELETE trigger locks the owner revision with `FOR UPDATE` after the usage row has been selected for deletion. | The service now prelocks owner revision → Assignment → usage row. A raw SQL DELETE still begins with usage row → owner revision and can invert against publication. Runtime direct DELETE must be denied or a DB-level operation/trigger protocol must be designed. |
| AttributeValueChoice guards (`0008`, `0009`, `0032`) | Choice/value triggers lock the value row and, in the integrity trigger, its owner revision. | The service now prelocks owner revision → Assignment → value row. Raw direct choice DML may still take value → owner revision; Runtime direct DML needs a reviewed boundary or trigger redesign. |
| GTIN approval guard (`0017`) | Approval trigger locks current assignment, then target package revision and/or identifier. | Django services now lock package revision(s) → identity chain → Assignment → current rows. Same-transaction locks are re-entrant, but a direct SQL status update can take the reverse order. Runtime direct approval DML must be denied or the trigger order changed in a reviewed migration. |
| Product Category transfer assignment-history guard (`0039`) | History trigger locks transfer aggregate then Product. | The application transfer helper's intended order is Category endpoints → Product → transfer aggregate → authority. Direct history INSERT is owner-only, so verify actual Runtime denial; do not infer safety from the helper alone. |

The Category Transfer request/decision triggers in `0039/0041` independently serialize Category endpoints → Product → transfer aggregate → authority rows; that order is coherent for the intended verifier path. Media derivative trigger locks Asset before Derivative, matching the Catalog media attach path. Measurement pin trigger locks SaleUnit then MeasurementUnit, matching VariantRevision creation. Category hierarchy and lifecycle triggers lock sorted Category or Product-family identities in their documented order.

**Gate:** before claiming the whole database lock graph closed, inspect effective privileges under the actual non-owner Runtime login for every row-level-triggered domain table above. If Runtime can issue direct INSERT/UPDATE/DELETE, either deny that DML and route through a fixed service/verifier API, or implement and test a database-side lock coordinator/trigger change. The current synthetic signed-verifier proof for governance tables does not establish privileges on these media, attribute-value, or GTIN tables.


## 16. MeasurementUnit revision-order finding reclassified (2026-11-22)

The §8.2 MeasurementUnit finding is **retracted as a deadlock inversion** after a shared-row analysis. `create_attribute_definition_revision()` locks the MeasurementUnit identity and then reads/locks the current PUBLISHED MeasurementUnitRevision. `publish_measurement_unit_revision()` locks a different DRAFT MeasurementUnitRevision row and then the MeasurementUnit identity. The two paths do not contend on the same revision row: published revisions are immutable and cannot be the DRAFT row being published. The publisher may wait for the unit identity, but the attribute-definition path does not wait for the publisher's draft revision row, so there is no wait-for cycle.

The extra revision-row lock and pointer-retry behavior added in Batch B are therefore unnecessary. Revert to locking the MeasurementUnit identity first, then reading the exact immutable current published revision without `select_for_update()`. Remove the order test that asserted the unnecessary revision lock. The prior full regression run #112 passed the implementation but does not make the unnecessary lock a justified architecture decision.

The Measurement services remain in the audit because the database trigger order still matters, but this particular path is not a confirmed inversion and must not be counted among the open deadlock families.


## 17. Cross-service PostgreSQL concurrency proof batch (2026-11-22)

Run #115 completed successfully for commit `f06a0cf14f16032659cd7e5b21204cdc0f0faff4`: [44993019706](https://github.com/reza-bagheri66/PM/actions/runs/44993019706). System checks, migration dry-run, and the full Catalog/Measurement regression passed. The workflow's separate targeted step was skipped by its condition.

Commit `04b07010cbb88fe9a58d53615c7d3d5cc7b668fb` adds independent-connection PostgreSQL concurrency tests for four previously identified cycles:

1. Brand alias mutation vs BrandRevision publication (owner identity ↔ permission Assignment).
2. Scalar attribute value update vs choice update (owner revision/Assignment/value-row order).
3. Catalog media usage removal vs publication (including the DELETE trigger's owner-revision lock).
4. GTIN correction request vs approval (package revision/identity/Assignment/current-assignment order).

It also reverts the unnecessary MeasurementUnit current-revision row lock and removes the associated classification test, per §16. Full PostgreSQL run #117 is pending: [44994402452](https://github.com/reza-bagheri66/PM/actions/runs/44994402452).

Media service-order correction commit `2c886f5da8b0d0710d12f3f5a144b4f9d2f5a314` remains under full run #116: [44993209370](https://github.com/reza-bagheri66/PM/actions/runs/44993209370). Run #117 is based on the newer commit and includes the media change as well; #116 is allowed to finish as a separate validation record.


## 18. Reclassification of earlier VariantPackage / AttributeDefinition / ProductRelationship findings (2026-11-22)

A fresh inspection of the current source (after the correction batches) narrows the earlier §5 list:

- `create_category_attribute()` currently locks CategoryRevision → AttributeDefinition identity → permission Assignment. This already matches the proposed AttributeDefinition Scope-create identity → Assignment order; the earlier Assignment → AttributeDefinition description is stale and is not an open inversion.
- Existing ProductRelationship edits currently lock endpoint revisions → Product-family identities → ProductRelationship identity → final permission Assignment. New ENTITY Scope creation for ProductRelationship is planned to lock ProductRelationship identity → Scope → Assignment. The earlier claim that relationship editing still takes Assignment before its identity is stale after the relationship-service correction; it is not an open inversion.
- `create_variant_package()` did have the confirmed Assignment → Product-family identity inversion and was corrected to identity → final Assignment.
- `create_variant_package_revision()` currently takes a `select_for_update()` on the pinned ProductVariantRevision before the Product-family identity chain. A shared-row review shows that this is not required to prevent a publication deadlock: the pinned ProductVariantRevision must already be PUBLISHED and is immutable, while a PublicationGroup can only contain a different DRAFT VariantPackageRevision row. Those are distinct revision rows. Both workflows acquire the shared Product → Model → Variant → VariantPackage identities in the same order. The pinned revision row lock is therefore an unnecessary lock, not a proven inversion.

The pinned ProductVariantRevision lock will be removed; the service will read the immutable published revision, lock Product-family identities, lock VariantPackage, revalidate the pinned revision/owner association, and perform final permission authorization. The corresponding test will assert identity → VariantPackage → Assignment and that no row lock is taken on the immutable pinned revision.

This supersedes the earlier VariantPackageRevision/publication inversion claim in §5 and the earlier CategoryAttribute/ProductRelationship Scope-create descriptions. The confirmed source-level corrections still required are the publication owner identity locks, relationship endpoint sort-key alignment, GTIN request/approval order, attribute value/choice order, and media usage removal order. Scope-create operations 4/5 remain blocked on their own target-lock, authority, event, Runtime DML, and actual-schema proof gates.


## 19. Publication member revision lock order normalized (2026-11-22)

A final source pass found that `publish_catalog_publication_group()` still acquired member ReviewRequest and revision rows one-by-one in presentation `position` order. Although ReviewRequest membership is OneToOne and the earlier shared-row analysis did not establish a live cross-group cycle, relying on presentation order was inconsistent with the required global lock protocol and made future dependencies harder to reason about.

Commit `9f55f24a2dda607d2f8ee50ad2d4303289880c2a` now locks PublicationGroupMember rows by PK, ReviewRequest rows by PK, and revision rows by the closed `_PUBLICATION_PRIORITY` then revision PK. It separately reconstructs the original member-position order for semantic processing. The test fixture deliberately supplies reversed member presentation order and asserts revision-row lock order remains BrandRevision → ProductRevision → ProductVariantRevision.

The same commit removes the unnecessary row lock on the immutable PUBLISHED ProductVariantRevision pinned by a new VariantPackageRevision. It reads the immutable pin, locks Product → Model → Variant → VariantPackage, revalidates the association, then performs final permission authorization. This resolves the false-positive classification in §18 in code, not only in documentation.

It also adds independent-connection PostgreSQL schedules for relationship edit vs publication and VariantPackage creation vs publication, complementing the Brand alias, attribute value, media usage, and GTIN request/approval schedules introduced in the prior batch.

## 20. Current verification state

- Run #136 (45010535395), commit 32a8f25bca6a3a74110e3ae542b0d232bfee1b5a: **SUCCESS**. Django system checks, migration dry-run, and full Catalog/Measurement PostgreSQL regression passed.
- Run #137 (45010691417), current branch HEAD e13121e4353d8421f94d1bb30bd0d0e75d4e4773: **SUCCESS**. Django system checks, migration dry-run, and full Catalog/Measurement PostgreSQL regression passed. This run includes the added ProductModel AttributeValue UPDATE path test for the legacy trigger.
- In both full-regression runs, the separate targeted-test step was skipped by workflow condition; the full regression step is the validation evidence. Do not describe the skipped step as a separate targeted pass.

The latest verified source commit is e13121e4353d8421f94d1bb30bd0d0e75d4e4773. The service-level multi-object Assignment lock correction and its PostgreSQL concurrency tests are included in this tested branch head. The global lock graph remains OPEN pending trigger/FK/implicit-lock analysis and actual-schema Runtime privilege evidence. Scope-create operations 4/5 remain blocked.

## 21. Current service lock-order matrix (source state after commit 9f55f24)

| Workflow | Current/proposed lock order | Status |
|---|---|---|
| Product lifecycle identity set | Product → ProductModel → ProductVariant | Existing shared helper; stable order |
| Category hierarchy revision | affected Category identities sorted PK → final permission Assignment | Existing service/trigger order |
| ProductRelationship revision edit | endpoint revisions sorted by level/identity/revision → Product-family identities → existing ProductRelationship identity → final Assignment(s) | Corrected; concurrency test added |
| VariantPackage identity creation | Product → Model → Variant → final Assignment | Corrected; concurrency test added |
| VariantPackage revision creation | Product → Model → Variant → VariantPackage → final Assignment; immutable published ProductVariantRevision is read, not row-locked | Corrected; pin association revalidated |
| CategoryAttribute creation | CategoryRevision → AttributeDefinition identity → final Assignment | Current source already follows this order |
| Attribute scalar/choice values | owner revision → final permission Assignment → value row → choice rows | Corrected; concurrency test added |
| Catalog media attach | owner revision → final Assignment → MediaAsset → MediaDerivative → usage insert | Existing order; derivative trigger aligns |
| Catalog media removal | owner revision → final Assignment → usage row → delete trigger (owner lock is re-entrant) | Corrected; concurrency test added |
| GTIN request | package revision(s) sorted → Product-family identity chain → final Assignment → current assignment row(s) sorted | Corrected; request/approval concurrency test added |
| GTIN approval | request row → package revision(s) sorted → Product-family identity chain → final Assignment(s) → current assignment rows sorted | Corrected; trigger direct-DML residual documented |
| Publication | Group → member rows PK → ReviewRequests PK → revision rows by _PUBLICATION_PRIORITY/PK → Category identities PK → Product-family identities → non-product owner identities rank/PK → final permission Assignments | Normalized in commit 9f55; reversed-member-order test added |
| CATEGORY/ENTITY Scope create | target identity chain → existing Scope (if any) → selected authority Assignment → create Scope/event/outcome atomically | Contract only; not implemented |
| Category Transfer SUBMIT/DECIDE/APPLY | sorted Category endpoints → Product → transfer aggregate → authority Assignment(s) | DB trigger/proof contract exists; Django workflow not implemented |
| GLOBAL first-admin bootstrap | User → GLOBAL Scope → first Assignment → Audit/Outbox | Command exists; owner/migrator isolation and Runtime denial remain open |
| Outbox delivery | dedicated worker claim/lease → delivery state transitions | Not implemented; dispatch remains disabled |

This matrix describes Django service paths and proposed governance paths. It does not supersede §15: raw direct DML can enter row-level triggers after acquiring child/current rows and may not follow the service order. Effective Runtime privileges and actual-schema denial tests are still required.


## 22. Multi-object permission Assignment lock-order correction and residual gates

The earlier source finding in this section is now **corrected in application code and covered by PostgreSQL tests**.

### Implemented service correction

The require_catalog_permissions(actor, checks) helper now:

1. Collects all requested permission codes and resolves the permitted role set.
2. Discovers candidate Assignment rows for every requested object/scope, including inactive rows.
3. Locks the combined candidate Assignment set in one query ordered by Assignment PK, using select_for_update(of=('self',)) so joined Scope rows are not accidentally locked.
4. Re-resolves every requested permission against the locked rows using the same narrowest-scope/PK ranking logic; inactive or otherwise non-qualifying rows do not authorize.
5. Fails closed if any check has no qualifying locked Assignment.

The helper is used for multi-object permission checks in publication group creation/execution, ProductRelationship source/target revision edits, and GTIN multi-revision request/review paths. This removes request/member/endpoint presentation order as the source of Assignment lock order.

### PostgreSQL evidence

The latest branch contains two independent-connection PostgreSQL tests in catalog/test_governance.py:

- Reversed Category-object request order: two workers request A→B and B→A permission checks; both must finish successfully without deadlock.
- Inactive candidate re-resolution: one connection locks and revokes an Assignment while another authorization transaction starts. The test observes the authorization connection waiting on the Assignment row, then verifies that after revocation it treats the locked row as inactive and resolves the active GLOBAL fallback instead.

Run #137 (45010691417) passed the full Catalog/Measurement PostgreSQL regression on the exact tested HEAD e13121e4353d8421f94d1bb30bd0d0e75d4e4773; the Django check and migration dry-run also passed.

### What this correction does not prove

This closes the specific application-level multi-object Assignment ordering gap described in the earlier version of §22. It does **not** establish that the complete database lock graph is acyclic. Remaining blockers include:

- Trigger-acquired owner/parent locks and row locks acquired before BEFORE DELETE/UPDATE triggers.
- Foreign-key checks, unique-index conflict waits, and other PostgreSQL implicit lock edges.
- Effective Runtime privileges on every trigger-sensitive Catalog table, not only Assignment/Audit/Outbox.
- Adversarial two-connection schedules that combine those database-level edges with the service paths.
- Actual-schema Runtime-login proof after the final least-privilege grant matrix and verifier integration exist.

The disposable signed-write harness is synthetic and is not evidence of effective privileges or trigger behavior under a real Runtime login against the actual Django Catalog schema. Its broad proof-only SELECT grant and its three-table direct-DML assertions must not be treated as the production grant matrix.



The older pending-run statements in §17 and the proposed removal of the immutable pinned ProductVariantRevision lock in §18 are historical snapshots. They are superseded by the current source state and verification in §§20–22: the unnecessary pin lock has been removed, and run #137 passed the full regression on the source HEAD. §15 remains an active residual gate because service ordering does not constrain arbitrary direct SQL.
**Status: SERVICE-LEVEL ASSIGNMENT BATCH LOCK — IMPLEMENTED / POSTGRESQL REGRESSION PASS. GLOBAL LOCK GRAPH — OPEN / BLOCKING. Scope-create operations 4/5 remain blocked.** No production database, Runtime role/grant, verifier DDL, migration, credential, or deployment was changed.


## 23. Expanded PostgreSQL trigger-acquired lock inventory (2026-11-22)

A targeted source audit of the effective migration definitions was extended beyond the four families listed in §15. The following trigger families acquire parent/owner rows after PostgreSQL has already selected/locked the row being inserted, updated, or deleted. The application services generally pre-acquire those parent rows first; a direct Runtime DML statement does not inherit that service order.

| Trigger family / affected table(s) | Trigger-acquired locks | Normal application/service order | Direct Runtime DML disposition |
|---|---|---|---|
| Attribute scalar values: `catalog_productattributevalue`, `catalog_productmodelattributevalue`, `catalog_productvariantattributevalue` (`0008`, `0009`, corrected legacy function in `0044`) | Owner Product/Model/Variant revision; for Model/Variant, also the owning ProductRevision; then CategoryRevision share lock | Owner revision chain → final permission Assignment → value row | Deny INSERT/UPDATE/DELETE. A raw child-row write can acquire the value tuple before its trigger waits on owner revision(s). |
| Attribute value choices: `catalog_attributevaluechoice` (`0008`, `0009`, `0032`) | Value row; owner revision and ProductRevision; cardinality trigger serializes additions on the value row | Owner revision → final permission Assignment → value row → choice rows | Deny INSERT/UPDATE/DELETE. Raw choice DML can acquire the choice tuple and then wait on value/owner rows, opposite the service prefix. |
| Category attribute configuration: `catalog_categoryattribute`, `catalog_categoryattributechoice` (`0009`) | CategoryRevision row; choice guard also resolves inherited parent configuration | CategoryRevision → AttributeDefinition identity (where applicable) → final Assignment → configuration row(s) | Deny INSERT/UPDATE/DELETE. A direct configuration-row write reaches the CategoryRevision lock from inside the trigger. |
| Category parent edges: `catalog_categoryrevision` (`0035`) | Sorted Category identity rows for the changed child/parent edge | Category identities in ascending PK order → revision write | Deny direct revision DML outside the governed service path; the trigger is a serialization guard, not an independent authorization boundary. |
| Catalog media usage: `catalog_catalogmediausage` (`0030`) | Owner Product/Model/Variant/Package revision with `FOR UPDATE` | Owner revision → final Assignment → usage row; DELETE trigger's owner lock is re-entrant | Deny INSERT/UPDATE/DELETE. Raw usage DML locks the usage tuple before the trigger acquires its owner revision. |
| GTIN approval request: `catalog_gtinchangerequest` (`0017`, replaced by `0042`) | On approval, target/prior VariantPackageRevision(s) in PK order, then GTINCurrentAssignment, and identifier where required; UPDATE already holds the request tuple | Request → package revision(s) → Product-family identities → final Assignment(s) → current assignment row(s); identifier last where applicable | Deny direct INSERT/UPDATE/DELETE to Runtime. Trigger integrity checks do not replace service authorization, and direct status UPDATE starts with the request tuple. |
| Product Category history: `catalog_productcategoryassignment` (`0038`, revised in `0039`) | TRANSFER history path locks transfer aggregate then Product; TRANSFER path requires table owner. INITIAL history is emitted by Product insert trigger | Category endpoints → Product → transfer aggregate → authority; INITIAL history is an AFTER Product INSERT consequence | Deny direct history DML. Runtime denial must be proven by effective privileges as well as the owner check. |
| Product Category transfer aggregate/decision: `catalog_productcategorytransfer`, `catalog_productcategorytransferdecision` (`0039`, `0041`) | Owner-only guard; Category endpoints sorted → Product → transfer; decision guard then locks exact authority Assignment; approval apply re-locks Assignment(s) and User(s) in PK order | Category endpoints → Product → transfer aggregate → exact authority Assignment(s) → append-only decisions / atomic apply | Runtime direct DML must be denied. The owner check is defense in depth, not a substitute for privilege assertions; a direct statement can already hold its target tuple before its trigger runs. |
| Governance protected writes: `catalog_catalogroleassignment`, `catalog_catalogauditevent`, `catalog_catalogoutboxevent` (`0020`, `0021`, `0034`, verifier proof) | Assignment immutability/revocation guards; Audit append-only; Outbox transition guard | Scope → authority Assignment → target Assignment(s) → Audit/Outbox atomically | Synthetic proof covers direct DML denial only for these three tables; actual-schema Runtime-login proof remains outstanding. |

### 23.1 What the source audit establishes

- The service-order fixes in §§13, 17–22 address normal Django service paths and the listed independent-connection schedules.
- The trigger functions above demonstrate that row-level trigger locks are acquired after the triggering statement has already targeted the child/request row. A service-level order cannot constrain arbitrary direct SQL under the same login.
- The Product Category transfer trigger family deliberately requires the table owner for protected transfer writes. This is useful defense in depth, but effective Runtime privilege denial still needs to be tested under the actual non-owner Runtime identity.
- The synthetic signed-write proof remains limited to Assignment, Audit, and Outbox. It does not establish Runtime DML denial on the attribute value/configuration, media usage, GTIN, CategoryRevision, Product Category history, transfer, Scope, or permission-registry tables.

### 23.2 Remaining proof requirement

Build an exhaustive effective-privilege matrix from the migrated schema, not from assumed Django defaults. For every Catalog table and sequence, capture `has_table_privilege`, `has_sequence_privilege`, schema privileges, role membership, table ownership, and EXECUTE privileges for the actual intended Runtime, owner, migrator, and verifier identities. Then attempt ORM-equivalent and raw SQL INSERT/UPDATE/DELETE/TRUNCATE/REFERENCES/TRIGGER operations for every trigger-sensitive table under a fresh Runtime connection.

The final Runtime grant model must be designed together with the synchronous Django service write model. Revoking DML from all domain tables without providing a fixed, narrowly scoped write API would break ordinary service writes; granting broad domain DML would leave the direct-SQL lock-order and authorization boundary unresolved. This is an architecture/integration gate, not a reason to grant privileges speculatively.

**Status: expanded static trigger inventory completed for the listed migration families; exhaustive FK/unique-index/implicit-lock graph and actual-schema Runtime privilege matrix remain OPEN. Scope-create operations 4/5 remain blocked.**


## 24. Additional revision, identity, relationship, review, and measurement trigger families (2026-11-22)

The second pass over migrations `0018`, `0022`, `0024`, and `0029` found additional lock-taking guards that must be included in the database-level graph. They are distinct from the attribute/media/GTIN/transfer families in §23.

| Trigger family / affected table(s) | Trigger-acquired locks | Normal application order / interpretation | Direct Runtime disposition |
|---|---|---|---|
| Measurement pins: `catalog_productvariantrevision` (`0018`) | SaleUnit → MeasurementUnit identity; the pinned MeasurementUnitRevision is read and validated as immutable/current | Service locks SaleUnit → MeasurementUnit before inserting/updating ProductVariantRevision. This is a cross-app lock edge and must remain in the combined Catalog/Measurement graph. | Deny direct revision DML outside the service boundary; test both Catalog and Measurement principals. |
| Measurement pins: `catalog_attributedefinitionrevision` (`0018`) | MeasurementUnit identity; exact published revision is validated | Attribute-definition revision service locks its owner identity and unit identity in the reviewed order; immutable published unit revision is read, not row-locked. | Deny direct revision DML outside the service boundary. |
| ProductRelationship publication: `catalog_productrelationshiprevision` (`0024`) | On PUBLISHED transition, Product identities sorted → ProductModel identities sorted → ProductVariant identities sorted, then validates exact current revision pins | Relationship service/publication prelocks endpoint revision rows, then Product-family identities in the same global order before the relationship revision write. This is a database assertion of the same endpoint serialization boundary. | Deny direct INSERT/UPDATE/DELETE to Runtime; the trigger does not perform the service's full actor/permission decision. |
| Product lifecycle: `catalog_product`, `catalog_productmodel`, `catalog_productvariant` (`0029`) | ProductModel creation locks parent Product; ProductVariant creation locks Product then optional ProductModel; lifecycle transitions validate approved review request and two approvals | Identity creation/lifecycle services must lock parent chain in Product → Model → Variant order before writing the child/status transition. | Deny direct lifecycle mutation to Runtime; caller-settable lifecycle GUC is not an authorization credential. |
| Product-family revision lifecycle: `catalog_productrevision`, `catalog_productmodelrevision`, `catalog_productvariantrevision`, `catalog_productrelationshiprevision` (`0029`) | Product revision locks Product; Model revision locks Product → Model; Variant revision locks Product → optional Model → Variant; Relationship revision locks complete endpoint ancestry Product → Model → Variant | Normal service helpers acquire the identity chain before revision writes. The trigger provides a second integrity/serialization check but does not make arbitrary child-first DML safe. | Deny direct revision DML to Runtime; preserve fixed service/verifier APIs and test their transaction boundaries. |
| Review decisions: `catalog_catalogreviewdecision` (`0022`, refreshed in `0029`) | BEFORE INSERT locks the target CatalogReviewRequest row and validates request state and submitter/creator separation | Review decision service locks the ReviewRequest before inserting the append-only decision, so the normal shared-row prefix is aligned. The request row is the serialization point for competing decisions. | Direct Runtime INSERT must be denied unless it is routed through the exact governed review service; trigger checks alone do not prove reviewer permission or final authorization. |

### 24.1 Reconciliation notes

- MeasurementUnit revision publication and AttributeDefinitionRevision pinning do not create a confirmed cycle on the immutable published revision: the publisher locks a distinct DRAFT revision, while the pinning path reads the immutable published revision after locking the unit identity. This preserves the reclassification in §16.
- ProductRelationship and Product-family lifecycle triggers reinforce the already documented identity order; they do not justify acquiring a newly discovered Category identity after Product locks. Category-parent discovery/revalidation remains governed by §2.1.
- ReviewRequest → ReviewDecision is a deliberate shared aggregate prefix. It must not be reversed by any future decision writer or bulk/raw SQL path.
- The presence of a trigger that rejects invalid state is not equivalent to authorization. A trigger that does not check the actor's exact permission and scope cannot replace the service authorization boundary.

**Status:** this extends the static inventory; it is not yet a complete proof of all trigger/FK/unique-index/implicit-lock edges. Effective Runtime privileges and adversarial actual-schema tests remain OPEN. Scope-create operations 4/5 remain blocked.


## 25. Initial migration and deferred-constraint trigger pass (2026-11-22)

A complete filename-level pass was performed over all 44 Catalog migration files and all 3 Measurement migration files. This section records the additional trigger families found in the early migrations that were not yet itemized in §§23–24.

| Family | Trigger behavior observed in migration source | Lock-graph treatment |
|---|---|---|
| Product / ProductModel / ProductVariant parent and revision guards (catalog/migrations/0001_initial.py) | Parent ownership consistency, immutable parent pointers, current-revision pointer validation, published revision immutability, and three deferred publication-dependency constraint triggers | The guards primarily validate row-local or referenced-row state; no explicit FOR UPDATE / FOR SHARE lock was found in this migration's trigger SQL. Deferred constraint triggers execute later in the transaction and must be included in concurrency tests, but are not themselves evidence of an explicit row-lock edge. FK checks and unique revision-number indexes still create implicit lock/wait edges. |
| Category revision guards and Product Category publication guards (0002_taxonomy.py) | Parent/revision ownership and immutability; deferred CategoryRevision publication and Product Category publication dependency checks | No explicit row-lock clause was found in the trigger SQL. The deferred checks are read/validation edges, not a substitute for service serialization. FK and unique-index waits remain in the database graph. |
| AttributeDefinition identity/revision guards (0003_attribute_definitions.py) | Identity and revision owner immutability, revision immutability, type consistency, current-revision pointer validation | No explicit row-lock clause found. Direct DML must still be constrained by the authorization/write boundary; immutable-state triggers do not authorize writes. |
| AttributeChoice identity/revision and pointer guards (0006_attribute_choices_and_category_restrictions.py) | Identity/revision ownership and immutability, pointer checks, CategoryAttributeChoice/CategoryAttribute configuration guards | These guards validate related identities/revisions and inherited configuration. The later 0009 integrity functions explicitly lock CategoryRevision rows; those lock edges are recorded in §23. |
| Brand revision and current-pointer guards (0011_brand_integrity.py) | Brand revision ownership/status and current published pointer validation | No explicit row-lock clause found in the trigger SQL. |
| VariantPackage identity/revision/current-pointer guards (0013_variant_package_integrity.py) | Package identity/revision consistency, package type validity, current revision pointer validation | No explicit row-lock clause found in the trigger SQL. The service-level Product-family and permission lock prefixes remain the serialization mechanism; FK/unique waits remain implicit. |
| Publication context guards (0027_catalog_publication_context_guards.py) | Validate that revision and identity pointer mutations have the expected review/publication context | No explicit row-lock clause found in these functions. Context GUCs are integrity context, not actor credentials or a direct-SQL authorization boundary. |
| Product Brand revision guard (0025_product_brand_revision.py) and Brand alias normalization (0026_brand_alias_normalization_guard.py) | Referential and normalization/uniqueness integrity | No explicit row-lock clause found in the trigger SQL. Unique alias indexes can still block concurrent conflicting writes. |
| Relationship review/scope guards (0024_product_relationship.py) | Relationship scope validity, exact review target linkage, and decision-state checks | The relationship publication identity locks are recorded in §24. Other review/scope checks do not themselves grant actor authorization. |
| Measurement identity/revision guards (measurement/migrations/0002_measurement_unit_revisions.py) | SaleUnit and MeasurementUnit identity constraints; revision state and pointer integrity; revision publication pointer and sequence updates | The revision guard explicitly locks the MeasurementUnit identity row; this is already represented in §24. Sequence advancement and pointer changes occur in the same transaction and must be covered by the Catalog + Measurement test graph. |

### 25.1 PostgreSQL implicit lock edges that source inspection cannot close

Even when a trigger body contains no explicit row-lock clause, a write can wait on other transactions through PostgreSQL's built-in mechanisms:

1. Foreign-key checks: inserting/updating a referencing row checks the referenced key and can acquire a KEY SHARE row lock on the referenced tuple. Parent key updates/deletes and child inserts can therefore form waits not visible as FOR UPDATE in trigger SQL.
2. Unique and exclusion constraints: concurrent inserts/updates of the same unique key can wait for the transaction owning the conflicting index entry; partial and conditional unique indexes are included.
3. Deferred constraints and constraint triggers: their checks may run at statement or transaction end and can observe rows changed by another transaction; the complete schedule must include commit-time behavior.
4. Indexes and sequences: index tuple conflicts, sequence advancement, and unique revision-number allocation are not represented by application select_for_update() calls.
5. Multi-table cascades / referential actions: the actual FK ON DELETE/ON UPDATE action and constraint timing determine additional writes and lock acquisition.

Therefore the source audit is now broad across the complete current migration filename set, but it is not a proof of the complete wait-for graph. The next required artifact is an actual-schema inventory from PostgreSQL catalogs: every FK (including deferrability and action), unique/exclusion constraint and backing index, constraint trigger, ordinary trigger, relation owner, sequence owner, and effective role privilege. This inventory must be paired with adversarial multi-connection schedules that include commit/rollback boundaries.

### 25.2 Runtime proof plan — actual schema, not synthetic names

For each intended login (Runtime, Owner, Migrator, Verifier), the proof must capture at minimum:

- current_user, session_user, effective role memberships and SET ROLE capability;
- schema USAGE/CREATE, table privileges SELECT/INSERT/UPDATE/DELETE/TRUNCATE/REFERENCES/TRIGGER, sequence USAGE/SELECT/UPDATE, and function EXECUTE;
- table, sequence, and SECURITY DEFINER function ownership;
- inherited and PUBLIC grants, default privileges, role attributes, and role memberships;
- direct ORM-equivalent and raw SQL attempts against every Catalog and Measurement table in the final Runtime model, including every trigger-sensitive table in §§23–24;
- expected successful service workflows under those same grants, so a broad REVOKE is not mistaken for a viable architecture.

The existing disposable proof remains a protocol prototype only: it uses synthetic catalog_catalogroleassignment, catalog_catalogauditevent, and catalog_catalogoutboxevent proof tables. It must not be described as proof of the migrated PinMarket schema.

Status: source pass covers all current Catalog and Measurement migration files; FK/unique/deferred/sequence wait-for proof and actual-schema Runtime privilege proof remain OPEN. Scope-create operations 4/5 remain blocked.


## 26. Disposable PostgreSQL 18 validation of the actual-schema inventory harness (2026-11-22)

The read-only inventory at `devtools/postgres_privilege_proof/inspect_actual_schema.sql` is now executed by `devtools/postgres_privilege_proof/run.sh` after all real Django migrations have been applied to the disposable PostgreSQL 18 database. The CI runner executes it in four contexts: the `pinmarket_runtime` login, the `pinmarket_migrator` login, and effective `pinmarket_owner` / `pinmarket_verifier` roles through `SET ROLE` (those two roles are intentionally `NOLOGIN`). The inventory includes database ownership and effective CONNECT/CREATE/TEMPORARY privileges in addition to schema/table/sequence/function ACLs, memberships, ownership, FK and other constraints, unique/exclusion indexes, and triggers.

GitHub Actions run **45015448147** passed on commit `e82b654f96b90b25bb07980d749dc2ecbf292b47`. The full disposable privilege-boundary proof also passed, including Runtime ORM/raw-SQL denials for the three protected governance tables, GUC spoofing resistance, signed command/replay checks, transaction atomicity, and migrator-versus-runtime DDL separation. The inventory SQL was successfully executed under all four contexts; the disposable container was removed by the runner.

**Evidence boundary:** this validates the inventory SQL against the real migrated PinMarket schema and validates the candidate privilege mechanism in a synthetic disposable role/grant setup. It does **not** establish the grants or role memberships of any existing development/production database, does not prove least-privilege grants for every ordinary application workflow, and does not prove direct-DML denial for every trigger-sensitive domain table. The actual deployed Runtime identity and its effective grants remain unverified. FK/unique/deferred/trigger wait-for schedules remain open. Scope-create operations 4/5 remain blocked.


## 27. Six-table protected-write denial proof extension (2026-11-22)

The disposable Runtime proof was extended to assert SELECT-only access and direct INSERT/UPDATE/DELETE denial for all six protected tables named in `POSTGRES_PRIVILEGED_WRITE_BOUNDARY_DECISION_v2.md`: Scope, RoleAssignment, AuditEvent, OutboxEvent, Permission, and RolePermission. The previously unasserted Scope/Permission/RolePermission tables now each have explicit raw SQL denial attempts. The proof also verifies PostgreSQL 18's `MAINTAIN` table privilege in the effective privilege inventory.

GitHub Actions run **45015795917** passed on commit `e22eb74b2dc28b95c1e28a4cecc0f94efa2ef770`. This is still a disposable, synthetic grant model. It does not prove actual deployment grants, normal application DML compatibility, or signed verifier support for Scope creation/publication. The actual Runtime role audit, trigger-sensitive table DML dispositions, and implicit-lock/wait-for graph remain open. Scope-create operations 4/5 remain blocked.


## 28. PostgreSQL catalog inventory — deferred FK and index footprint (2026-11-22)

The successful PostgreSQL 18 inventory run **45015795917** was also used to summarize the migrated Catalog/Measurement schema from the first Runtime-login inventory context:

- 209 foreign keys exist across the public schema; **171** are owned by Catalog/Measurement tables.
- All 171 Catalog/Measurement foreign keys are validated and `DEFERRABLE INITIALLY DEFERRED`; all report `ON UPDATE NO ACTION` and `ON DELETE NO ACTION`.
- The 171 references target 111 Catalog tables, 49 Accounts tables, 9 Measurement tables, and 2 Media Assets tables.
- The Catalog/Measurement schema contains 134 unique/primary index entries (all B-tree; 45 partial; no exclusion indexes) and 123 non-internal trigger rows.

This confirms that the current migrated schema has a substantial deferred-FK surface. Service-level `select_for_update()` ordering alone cannot establish the complete wait-for graph: FK key-share checks may be deferred until transaction end, and unique-index conflicts and trigger-induced waits must be included in adversarial commit-time schedules. The inventory is from a disposable database built with the real migrations; it does not certify an existing development/production database. Complete FK/unique/deferred/trigger concurrency proof remains OPEN, and Scope-create operations 4/5 remain blocked.


## 29. Partial unique-index conflict families and required race schedules (2026-11-22)

The same PostgreSQL 18 inventory identified **45 partial unique B-tree indexes** within Catalog/Measurement (among 134 total unique/primary B-tree indexes; no exclusion indexes). They group as follows:

| Table family | Partial unique indexes | Required adversarial schedule |
|---|---:|---|
| `AttributeValueChoice` | 3 | Concurrent choice attachment to the same Product/Model/Variant attribute value; owner/value lock order plus duplicate-key wait |
| `CatalogMediaUsage` | 12 | Concurrent attach/remove/reorder/primary changes for the same owner revision, asset, role, and position |
| `CatalogReviewRequest` | 12 | Concurrent review-request creation and decision transitions for the same target identity/revision and active lifecycle |
| `CatalogRoleAssignment` | 1 | Concurrent grant/revoke and duplicate active user/role/scope assignment |
| `CatalogScope` | 10 | Concurrent GLOBAL/CATEGORY/ENTITY Scope creation for the same target; includes the unique GLOBAL scope and target-specific scope keys |
| `GTINChangeRequest` | 3 | Concurrent PENDING requests sharing identifier, prior assignment, or target revision |
| `ProductCategoryAssignment` / `ProductCategoryTransfer` | 3 | Concurrent initial assignment and open transfer creation/finalization for the same Product/transfer |
| `MeasurementUnit` | 1 | Concurrent base-unit designation for the same MeasurementDimension |

These are unique-index wait edges, not ordinary row-lock edges. The source-level lock order and current passing concurrency tests do not prove every index-conflict schedule is deadlock-free, especially when a transaction holds other identity, revision, Assignment, or aggregate locks while waiting on an index conflict. Add independent-connection tests for each family or document a rigorous reason why a particular pair cannot form a cycle. Scope and transfer schedules remain especially relevant to blocked Scope-create and Category Transfer work. The complete wait-for graph remains OPEN.



## 30. Scope target identity lock-order implementation update (2026-11-22)

This section supersedes the `CATEGORY/ENTITY Scope create` row in §21 where it says “Contract only; not implemented.” That wording is stale for the current branch.

### 30.1 Current Django service behavior

`catalog.services.authorization.get_or_create_catalog_scope()` now calls `_lock_scope_target_identity()` before reading/creating Scope or locking the authority Assignment.

The implemented order is:

1. Discover the target's parent IDs without retaining them as authority.
2. For Product-family targets, lock the current Category identity first when present.
3. Lock the Product → ProductModel → ProductVariant chain through the shared identity helper; for VariantPackage, lock the parent chain and then the package.
4. Re-read and validate the complete locked parent/category chain against the optimistic discovery values. If a parent or category changed, abort rather than authorize using stale target data.
5. Lock an existing Scope, if present.
6. Lock/re-evaluate the selected authority Assignment.
7. Create-or-return the Scope and append the creation Audit/Outbox event in the same transaction.

For Category targets, the Category identity is locked before Scope/Assignment. Non-product identities (AttributeDefinition, AttributeChoice, Brand, ProductRelationship) are re-read under their identity-row lock.

### 30.2 Current PostgreSQL evidence

The current tests cover:
- existing Scope lookup versus a concurrent grant, preserving Scope-before-Assignment ordering;
- Category target identity lock before Scope/authority;
- Product ENTITY Scope creation waiting on its owning Category lock;
- complete Variant parent-chain revalidation in the Scope target path.

The final current branch commit at the time of the regression was `8c6023cd178fae7de26c01d85020d635d19665f9`. GitHub Actions run **45018713062** passed the Django checks, migration dry-run, and full Catalog/Measurement PostgreSQL regression. The workflow's separate targeted-test step was skipped; the full regression is the evidence.

### 30.3 Remaining boundary

The Django ORM Scope creation service and its lock-order correction are implemented and regression-tested. The signed PostgreSQL Scope-create verifier is **not** implemented. The service still uses the current ORM write context and the Audit/Outbox ORM append path; therefore this evidence does not prove compatibility with the target least-privilege Runtime login.

Scope-create operations 4/5 remain blocked for the signed verifier/actual Runtime privilege stage. Do not write verifier DDL, grant Runtime direct Scope DML, or treat caller-settable GUCs as authorization. The Product identity category authority is `Product.category` (not a published-revision-derived value); the corresponding implementation and test evidence are recorded in `CATALOG_IDENTITY_CATEGORY_AUTHORITY_DECISION_v1.md` and the reconciliation addendum to `CATALOG_PROTECTED_WRITE_PATH_AUDIT_v2.md`.

No migration, database role/grant, credential, verifier DDL, deployment, or merge was performed by this update.



## 31. Implicit joined-row lock in AttributeValueChoice update (2026-11-22)

A further pass over Django's actual `select_for_update()` queries found an implicit lock target not represented in the earlier §12 service-order summary.

Before correction, `set_attribute_value_choices()` used:

```python
model.objects.select_for_update().select_related(
    "attribute_definition_revision__attribute_definition"
).get(pk=value_id)
```

On PostgreSQL, Django's default `select_for_update()` locks selected rows from joined `select_related()` relations unless `of=(...)` narrows the lock target. The query therefore locked the value row and its AttributeDefinitionRevision/AttributeDefinition rows.

That created a possible cycle with `create_attribute_definition_revision()`:
- definition-revision creation locks AttributeDefinition, then its permission Assignment;
- choice replacement locks the owner revision and permission Assignment, then the value row, and implicitly attempted to lock AttributeDefinitionRevision/AttributeDefinition.

When both paths use the same global Editor Assignment, the wait graph can be Assignment → AttributeDefinition versus AttributeDefinition → Assignment.

**Source correction:** commit `e5b1e61170aff1bdb40ab7cbd696d78e43bccfd7` changes the choice query to `select_for_update(of=("self",))`. The immutable published definition rows remain joined for reading but are no longer locked by this operation.

**Regression test:** commit `5bcbe46d47285da44b5b0d8ece8ffef501b08a9a` adds `test_choice_update_does_not_lock_joined_definition_rows_after_permission`. It holds the shared Assignment in the choice writer, starts a competing definition-revision writer, verifies that the latter waits on the Assignment, then requires both operations to complete without a deadlock. The test itself **PASSED** in PostgreSQL CI run **45022836068** (354 tests executed; 353 passed). The run's sole error was an unrelated missing fixture import in the review-request test, fixed in commit `b7622cc7f4e38a1a4b9a5c79203dfc56961fe715`. The final combined regression **45023215102** is in progress. The lock correction is test-verified; the overall regression is not yet green.

This finding also updates the Runtime lock privilege matrix: the joined rows must not be treated as lock targets once `of=("self",)` is in place. Any future `select_related()` added to a `select_for_update()` query must explicitly review `of` and the resulting lock set.


## 19. Publication-group and ReviewRequest concurrency reconciliation (2026-12-05)

This section is a source-level refinement of schedule-coverage rows 9 and 10. It is not implementation authorization and does not claim a new test pass.

### 19.1 Multi-member publication groups

The current group publication path locks the group, member rows by PK, request rows by PK, revision rows by model-priority/PK, dependent identities in stable order, and only then permission Assignments. Member position is presentation metadata and is applied after lock acquisition. Group creation locks its request set by PK before creating group/member rows. The existing reversed-member-order test verifies the revision ordering contract.

Preserve that test. A new two-connection schedule is justified only if two valid transactions can actually contend on the same mutable rows in a way not already excluded by request/member uniqueness and revision immutability. Until that concrete schedule is identified or waived with a proof, classify row 9 as PARTIAL, not closed.

### 19.2 Review decision / withdrawal / group creation

For revision ReviewRequests, decision and withdrawal both lock the request before status checks and permission Assignment locks. Group creation locks the selected requests in ascending PK order, accepts only APPROVED PUBLISH requests, then locks dependent identities and publisher permissions. Therefore, operations on the same request serialize at the ReviewRequest row; the post-lock status determines which command may proceed. Withdrawal is limited to SUBMITTED/IN_REVIEW, whereas group creation requires APPROVED.

Existing tests do not provide a combined independent-connection proof for DECIDE-vs-group-create or WITHDRAW-vs-group-create, including Audit/Outbox atomicity. Add only these pairwise schedules against the same valid PUBLISH request, and assert one legal terminal outcome, no duplicate group/member, and matching persisted events. Do not manufacture a lifecycle-request race: its target shape differs and it is not a member of a publication group.

### 19.3 Current disposition

- Row 9: PARTIAL — source ordering and an existing reversed-order regression are present; no duplicate sort-only test. Determine whether a concrete shared-row two-connection schedule exists.
- Row 10: OPEN — add the minimum pairwise ReviewRequest interleavings and atomic event assertions.
- These findings do not close the global lock graph, the actual Runtime privilege boundary, or C8.1. No verifier DDL, migration, role/grant, key/secret, database, or deployment action is authorized by this reconciliation.


## 20. Final disposition of publication member-order schedule and exact row-10 test plan (2026-12-05)

### 20.1 Row 9 — close by structural proof, retain regression

The row-9 concern is specifically whether different member/input orders can produce opposite lock acquisition over the same mutable rows. Current invariants prevent that schedule:

- `CatalogPublicationGroupMember.review_request` is a OneToOne relation, so one ReviewRequest cannot be a member of two groups.
- `CatalogReviewRequest` has a conditional unique constraint for each revision-target FK, so a revision target has one review request.
- `create_catalog_publication_group()` locks its selected requests in ascending PK order; a second group attempt for an already-member request serializes on that request and then fails the membership check.
- `publish_catalog_publication_group()` locks its own member rows by PK, requests by PK, then revisions by the closed model-priority/PK order. The existing reversed-member-order test protects the revision ordering.
- Shared Category identity rows are locked by ascending PK. Shared Product-family identities and ancestors are locked by `lock_identity_set()` in Product → ProductModel → ProductVariant order, each by ascending PK.

Thus valid groups have disjoint membership/request/revision lock rows; where owner/dependency identities overlap, the shared rows are acquired in a common deterministic order. No valid pair of opposite member orders creates a shared-row inversion for this schedule. **Close row 9 by structural proof**, keep the existing test, and do not add a synthetic concurrency test. This closure is limited to the member-order schedule; it does not close database trigger/FK/unique-index waits elsewhere in C8.1.

### 20.2 Row 10 — three deterministic PostgreSQL schedules

Use a PostgreSQL-only `TransactionTestCase`, separate worker-thread connections (`close_old_connections()`), bounded lock timeouts, and deterministic Events. A test-only wrapper around the `CatalogReviewRequest.objects.select_for_update().get()` result may pause the first worker *after* it has acquired the request row lock. Start the competing service worker, verify its backend is waiting on a PostgreSQL Lock for the ReviewRequest query (using `pg_stat_activity`), then release the first worker. Do not use timing sleeps as the synchronization proof.

All three schedules use one valid PUBLISH ReviewRequest in `IN_REVIEW`, with independent editor/submitter, reviewer, and publisher actors:

1. **DECIDE wins → group creation waits → succeeds.** Reviewer approves while holding the ReviewRequest row; group creation must wait, then observe APPROVED and create exactly one group/member. Final state: request APPROVED, exactly one APPROVE decision, one `REVIEW_APPROVE` audit paired with `catalog.review.approve.v1` Outbox, and one `PUBLICATION_GROUP_CREATED` audit paired with `catalog.publication_group.created.v1` Outbox. Verify event IDs/audit linkage and membership points to the exact request.
2. **Group creation wins → decision waits → group rejected, decision succeeds.** Group creation holds the row while status is IN_REVIEW; after release it must raise the service's expected ValidationError and create no group/member or group-created audit/outbox. The waiting decision then approves. Final state: request APPROVED, one APPROVE decision/event pair, zero group/member and zero group-created event pair.
3. **WITHDRAW wins → group creation waits → group rejected.** Submitter withdraws while holding the ReviewRequest row; group creation waits, then observes WITHDRAWN and raises ValidationError. Final state: request WITHDRAWN, no decision, one `REVIEW_WITHDRAWN` audit paired with `catalog.review.withdrawn.v1` Outbox, and zero group/member/group-created event pair.

For each event pair, assert exactly one Audit row and one Outbox row for the expected event type, matching event UUID and `payload.audit_event_id`; assert no orphaned or duplicate event. Assert worker threads finish, the competing worker demonstrably waited on the target row, and no deadlock/lock-timeout outcome occurred.

The third schedule is not redundant with the first two: WITHDRAWN is a distinct terminal state, and group creation must not admit it. A fourth group-first-vs-withdraw schedule is not required for the minimum set: it has the same precondition (`IN_REVIEW`) and same group rejection as schedule 2, while schedule 3 proves the distinct terminal state is re-read after waiting.

### 20.3 Implementation boundary

This is a test specification only. Do not change service lock order unless a test demonstrates a real defect. Do not change model constraints, migrations, or event contracts for this row. Run only the new focused PostgreSQL tests plus directly affected review/publication tests after implementation; no Full Suite and no workflow dispatch without separate need/authorization.


## 21. Row-10 race tests implemented; PostgreSQL execution pending (2026-12-05)

The three schedules specified in §20.2 have been added to catalog/test_review_workflow.py as CatalogReviewPublicationRaceConcurrencyTests:

- DECIDE-first / group-create-second: group creation must wait for the ReviewRequest lock and then succeed.
- Group-create-first / DECIDE-second: group creation must reject the IN_REVIEW request; the waiting decision then succeeds.
- WITHDRAW-first / group-create-second: group creation must wait and then reject the WITHDRAWN request.

The test harness uses independent thread-local database connections, bounded PostgreSQL lock timeouts, an after-lock test wrapper, and pg_stat_activity confirmation of the competing ReviewRequest lock wait. Each schedule asserts terminal request state, decisions, group/member presence or absence, worker termination, and the exact Audit/Outbox event pair including shared event UUID and audit_event_id linkage.

No production lock order, service, model, migration, SQL, or event contract was changed.

**Status:** test implementation is committed, but the tests have not been executed. This session has neither a checked-out repository/PostgreSQL runtime nor a GitHub Actions dispatch capability. Run only python manage.py test catalog.test_review_workflow.CatalogReviewPublicationRaceConcurrencyTests against PostgreSQL. Do not mark row 10 closed until the three schedules pass. Row 9 remains closed by its scoped structural proof; C8.1 remains OPEN/BLOCKING and C8.2 remains blocked.


## 22. Row-10 focused PostgreSQL verification result (2026-12-05)

The three schedules specified in §20.2 and implemented in §21 have now passed on PostgreSQL 18.6. GitHub Actions run [47545642030](https://github.com/reza-7367/pinmarket-product/actions/runs/47545642030), tested commit `e006f0aade3b29498dadf449bdedc0cea025471f`, executed `catalog.test_review_workflow.CatalogReviewPublicationRaceConcurrencyTests`: **3 tests, 3.608 seconds, OK**. The passing schedules were DECIDE-first/group-create-second, group-create-first/DECIDE-second, and WITHDRAW-first/group-create-second. The tests confirmed the competing backend actually waited on the ReviewRequest row and verified final aggregate state plus exact paired Audit/Outbox identity and `audit_event_id` linkage. The full Catalog/Measurement regression was skipped; no Full Suite was run. Django emitted a non-fatal GIS warning because the runner had GDAL 3.8.4 (GDAL 3.9+ is recommended for spatial-reference file/network blocking).

**Updated disposition:** row 9 remains CLOSED by structural proof, limited to opposite member-order inversion. Row 10 is CLOSED for the three specified same-ReviewRequest schedules, based on this focused PostgreSQL 18 execution. This is not global C8.1 acceptance: remaining partial/open schedules, actual non-owner Runtime effective grants, actual-schema signed verifier integration, and database-level FK/deferred/trigger/unique-index wait edges remain unresolved. C8.2 remains blocked. No production service, model, migration, SQL, role/grant, key/secret, database, or deployment change was made by this verification update.

## 23. Row-1 endpoint revision lock-prefix disposition (2026-12-05)

A read-only comparison of relationship creation, publication dependency validation, and the shared lifecycle lock helper establishes a common service-level lock prefix:

- Both relationship revision creation and publication lock endpoint revisions in `(typed level, identity PK, revision PK)` order. `_ENDPOINTS` uses `product`, `product_model`, and `product_variant`, matching the keys used by publication's `endpoint_specs`.
- Both then use `require_identity_set_effectively_active()` / `lock_identity_set()`, which locks Product → ProductModel → ProductVariant and ascending PK within each level, including parent identities.
- Existing relationship edits lock the existing `ProductRelationship` identity after the endpoint prefix; publication locks the relationship owner after endpoint revision and identity locks. New relationship creation has no pre-existing relationship identity row and inserts the new identity only after the same endpoint prefix.
- Publication's additional group/member/request and relationship-target revision locks have no corresponding acquisition in relationship creation, so they do not create a reverse shared-row edge for this pairwise schedule.

**Disposition:** row 1 is CLOSED by application-service lock-prefix structural proof for both new and existing ProductRelationship paths. Preserve `test_endpoint_revision_locks_match_publication_identity_order` and `test_relationship_edit_and_publication_do_not_invert_revision_identity_assignment`; no duplicate two-connection test is justified absent a changed contract or reproduced defect. This does not close implicit FK/deferred/trigger/unique-index waits or direct SQL behavior; those remain global C8.1 database-level gates. No test, SQL, migration, or workflow was run for this static review.

## C8.1 row-4 source reconciliation — 2026-12-05

The schedule-coverage report's row-4 inventory was stale: the current branch already contains `catalog/test_governance.py::CatalogAttributeScopeLockOrderTests::test_category_attribute_and_entity_scope_creation_serialize_on_definition_identity`. The test is independent-connection PostgreSQL coverage and must be preserved, not duplicated.

Source lock-prefix comparison:

1. `create_category_attribute()`: CategoryRevision → AttributeDefinition → final `catalog.edit_draft` Assignment resolution → CategoryAttribute/choice writes.
2. `get_or_create_catalog_scope()` for AttributeDefinition: AttributeDefinition identity lock/re-read → existing Scope lock if present → final scope-management Assignment resolution; when no Scope exists, authority is resolved before Scope insertion.
3. CategoryAttribute creation does not lock CatalogScope, so the Scope row adds no reverse shared-row edge for this pair. Both paths serialize on the same AttributeDefinition identity before their relevant authorization Assignment work.

The existing test deliberately holds the CategoryAttribute transaction after the CategoryRevision and AttributeDefinition locks, confirms the independent ENTITY Scope worker is actually waiting on the AttributeDefinition row via `pg_stat_activity`, then checks both operations complete and exactly one row of each type exists.

**Disposition: PASS — the exact row-4 independent-connection PostgreSQL test passed on PostgreSQL 18.6 / PostGIS 3.6.4 in Actions run #19.** Preserve the existing test; do not add a duplicate. This is service-level schedule evidence only. Global database-level wait edges and actual Runtime privileges remain unresolved; C8.1 remains OPEN / BLOCKING and C8.2 remains blocked.


## C8.1 row-5 source reconciliation — 2026-12-05

ProductRelationship edit and ProductRelationship ENTITY Scope creation were compared read-only. `create_product_relationship_revision(relationship_id=...)` locks endpoint revisions → endpoint identity set → ProductRelationship identity → batched final edit-draft Assignments. `get_or_create_catalog_scope(scope_type="ENTITY", target=ProductRelationship)` locks/re-reads the same ProductRelationship identity → existing Scope (if present) → scope-management Assignment; for a missing Scope it authorizes before the Scope insert.

Both paths acquire the shared ProductRelationship identity before final Assignment authorization. Scope creation does not acquire endpoint rows, and relationship editing does not acquire CatalogScope, so no reverse shared-row edge was found in this pairwise service schedule.

The exact race was subsequently added and passed: `ProductRelationshipConcurrencyTests.test_relationship_edit_and_entity_scope_creation_serialize_on_relationship_identity` in GitHub Actions run #22 on PostgreSQL 18.6 / PostGIS 3.6.4 (1 test, 2.595s). It observed the Scope worker waiting on the ProductRelationship identity and verified both operations completed, exactly one ENTITY Scope existed, and one Scope-created Audit/Outbox event was recorded. Preserve this test; do not add a duplicate.

Global database-level FK/deferred/trigger/unique-index waits and actual non-owner Runtime grants remain unresolved. C8.1 remains OPEN / BLOCKING; C8.2 remains blocked.


## C8.1 row-7 source reconciliation — existing Scope vs grant/revoke authority (2026-12-05)

**Disposition: PASS —** `CatalogScopeAssignmentLockOrderTests.test_revoking_scope_management_authority_blocks_waiting_existing_scope_lookup` passed in Actions run #24 on PostgreSQL 18.6 / PostGIS 3.6.4 (1 test, 1.211s). It observed the lookup waiting on `catalog_catalogscope`; after revocation committed, the lookup raised `PermissionDenied`, the Assignment was inactive, and no Scope-created event was recorded.

Read-only source comparison on the active branch:

- Existing Scope lookup in `get_or_create_catalog_scope()`: lock/re-read target identity chain → lock existing `CatalogScope` → resolve and lock the actor's narrowest active `catalog.permission_manage` Assignment. The authority check is performed after the Scope lock, so a caller waiting behind a grant/revoke does not rely on an earlier unlocked authority result.
- `grant_catalog_role()`: lock target Scope → lock/revalidate scope-management authority → lock any existing active target Assignment → insert the grant. This matches the Scope-before-Assignment prefix.
- `revoke_catalog_role()`: discover the target Assignment's `scope_id` without locking it → lock that Scope → lock authority candidates and target Assignment together in ascending Assignment PK order → reselect current authority → revoke. The unlocked `scope_id` read is discovery only; the later Scope and Assignment locks establish the mutation order.
- For grant/revoke operations on the same Scope, the Scope row is the shared serialization point. No reverse Scope/Assignment edge was found in these service paths. When a broader authority Assignment (for example, GLOBAL) is used to authorize a lookup on a narrower Scope, revocation may contend on that Assignment but the Scope lookup does not subsequently acquire the authority Scope row; no pairwise cycle was identified from this path.

Existing coverage:

- `CatalogScopeAssignmentLockOrderTests.test_existing_scope_lookup_locks_scope_before_actor_assignment` holds a grant transaction's Scope lock, verifies the existing-Scope lookup waits on a PostgreSQL lock, then confirms both operations finish and one active grant exists.
- `RevokeCatalogRoleLockOrderTests.test_self_revoke_of_lower_pk_assignment_does_not_deadlock` and `test_revoking_another_users_assignment_does_not_deadlock` cover revoke Assignment ordering, but neither combines revocation of the lookup actor's authority with a concurrent existing-Scope lookup.

**Executed test:** `CatalogScopeAssignmentLockOrderTests.test_revoking_scope_management_authority_blocks_waiting_existing_scope_lookup` passed in Actions run #24 (1 test, 1.211s). It observed a real wait on `catalog_catalogscope`; after revocation committed, the lookup raised `PermissionDenied`, the Assignment was inactive, no Scope-created event was appended, and both workers terminated.

**Execution:** the exact race passed on PostgreSQL 18.6 / PostGIS 3.6.4. No production service, model, migration, SQL, grant, or deployment change was made.

C8.1 remains OPEN / BLOCKING. This row does not close direct-SQL behavior, FK/deferred checks, trigger-acquired locks, unique-index waits, signed verifier integration, or the actual non-owner Runtime effective-grant matrix. C8.2 remains blocked.


## C8.1 row-8 source reconciliation — concurrent Scope creation and revocation of the loser (2026-12-05)

**Disposition: PASS —** `CatalogScopeAssignmentLockOrderTests.test_scope_creation_loser_is_denied_after_authority_revocation` passed in Actions run #25 on PostgreSQL 18.6 / PostGIS 3.6.4 (1 test, 2.069s). The loser was observed waiting on `catalog_category`; after the winner committed and the loser's authority was revoked, the loser was denied. Exactly one Scope and one creation event remained.

Read-only source/test review on the active branch:

- Service-level CATEGORY Scope creation first locks/re-reads the target Category through `_lock_scope_target_identity()`, then looks for and locks an existing Scope. If another actor has already created it, the caller must pass a fresh `catalog.permission_manage` check against that existing Scope before the service returns it.
- `test_concurrent_same_category_scope_creation_is_idempotent` already races two valid administrators through `get_or_create_catalog_scope()`; it asserts one creator, one existing-Scope result, the same Scope PK, and exactly one Scope row.
- `test_concurrent_category_scope_inserts_wait_then_unique_index_rejects_duplicate` separately proves that concurrent direct Scope inserts wait on the unique-index conflict and leave one row. It is a low-level uniqueness test, not the service-level two-actor authority race.
- Row 7's proposed revoke-vs-existing-Scope lookup covers an already-existing Scope. It does not cover the second actor losing a concurrent first-creation race and then attempting to use the winner's Scope.

**Executed test:** `CatalogScopeAssignmentLockOrderTests.test_scope_creation_loser_is_denied_after_authority_revocation` passed in Actions run #25 (1 test, 2.069s). It observed the loser waiting on `catalog_category`, then verified the winner created exactly one Scope and one creation event while the loser was denied after its management Assignment was revoked.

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

**Executed tests:** `CatalogMediaUsageLockOrderConcurrencyTests.test_rights_review_wins_then_waiting_media_attach_succeeds` and `test_media_attach_wins_then_waiting_rights_review_rejects_attach` passed in Actions run #28 (2 tests, 7.370s). Both observed a real wait on `media_assets_mediaasset`; review-first ended READY/APPROVED with one Usage referencing the exact Asset/Derivative, while attach-first created no Usage during QUARANTINED/PENDING and then review succeeded.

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



## 2026-12-05 — C8.1 focused PostgreSQL execution update

The scoped GitHub Actions trigger now reads one test label per line without shell escape ambiguity. Controlled pushes to `catalog-test-run/**` filtered to `.github/catalog-test-trigger.txt` execute only the listed test labels; the existing `workflow_dispatch` interface remains available. GitHub documents that branch and path filters are applied together: https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#onpushpull_requestpull_request_targetpathspaths-ignore.

All runs below used PostgreSQL 18.6 / PostGIS 3.6.4. Django system checks and `makemigrations --check --dry-run` passed. The only warning was non-fatal `gis.W001` due to runner GDAL 3.8.4. Full Catalog/Measurement regression was intentionally skipped.

- **Row 5 — PASS:** `test_relationship_edit_and_entity_scope_creation_serialize_on_relationship_identity`; Actions run #22, 1 test / 2.595s: https://github.com/reza-7367/pinmarket-product/actions/runs/47552804587.
- **Row 7 — PASS:** `test_revoking_scope_management_authority_blocks_waiting_existing_scope_lookup`; Actions run #24, 1 test / 1.211s: https://github.com/reza-7367/pinmarket-product/actions/runs/47552891935.
- **Row 8 — PASS:** `test_scope_creation_loser_is_denied_after_authority_revocation`; Actions run #25, 1 test / 2.069s: https://github.com/reza-7367/pinmarket-product/actions/runs/47553033469.
- **Row 11 — PASS:** `test_rights_review_wins_then_waiting_media_attach_succeeds` and `test_media_attach_wins_then_waiting_rights_review_rejects_attach`; Actions run #28, 2 tests / 7.370s: https://github.com/reza-7367/pinmarket-product/actions/runs/47553411070.

The validated tests are integrated into the active branch. These results close only their specified application-service schedules. C8.1 remains **OPEN / BLOCKING** until global database-level wait edges, direct-DML dispositions, signed verifier integration and actual non-owner Runtime effective grants are proven. Rows 6 and 12 remain blocked; C8.2 remains blocked.


## 2026-12-05 — Direct-DML attribute-value trigger lock-order reconciliation

Migration 0043's guard used joined `FOR UPDATE OF` locks for MODEL/VARIANT owner and Product revisions, then acquired CategoryRevision. The application service `_lock_attribute_owner_revision_chain()` and publication priority instead define CategoryRevision → ProductRevision → dependent revision. This was a potential direct-DML lock-order inversion not covered by service-path schedules.

Migration 0048 replaces the function body without rewriting historical migration 0043. It first discovers the revision chain without locks, then acquires CategoryRevision, ProductRevision, and the dependent owner revision sequentially, rechecking the ProductRevision category pin and the dependent revision's ProductRevision association after locks are held. The PRODUCT path follows CategoryRevision → ProductRevision; MODEL and VARIANT extend that prefix to their respective owner revision.

The MODEL direct-insert interleaving test passed in Actions run [47561078279](https://github.com/reza-7367/pinmarket-product/actions/runs/47561078279) on PostgreSQL 18.6 / PostGIS 3.6.4 (1 targeted test). The test uses independent connections and proves the trigger does not invert the publication ProductRevision → ModelRevision lock prefix. It does not establish all implicit FK/deferred/unique-index edges, separately exercise PRODUCT/VARIANT direct-DML schedules, or prove the actual Runtime privilege matrix. Keep C8.1 OPEN until the full actual-schema graph and Runtime gates are accepted.


## 10. Direct-DML extension — AttributeValueChoice triggers (2026-12-05)

The migration 0048 typed AttributeValue guard correction does not close the separate AttributeValueChoice trigger path.

- `catalog_attribute_value_choice_cardinality_guard_fn()` (migration 0032) locks the AttributeValue row first on INSERT.
- `catalog_attribute_value_choice_integrity_guard_fn()` (migration 0009) subsequently locks the value row and joined Product/Model/Variant owner revisions, then CategoryRevision.
- The trigger names sort alphabetically as cardinality before integrity, making the INSERT sequence value-first.
- `set_attribute_value_choices()` uses the opposite supported order: CategoryRevision → ProductRevision → dependent owner revision → final permission Assignment → AttributeValue.

This is a source-proven candidate inversion for direct INSERT. The integrity function's DELETE branch also locks the value/owner chain through a joined locking query and must be corrected. No PostgreSQL deadlock was reproduced in this audit.

**Required correction:** a forward-only migration after 0048 must redefine both trigger functions. Each branch must discover parent IDs without retained locks, then acquire CategoryRevision → ProductRevision → dependent Model/Variant revision → AttributeValue, revalidate the FK/category pins, and only then perform cardinality/effective-configuration/choice validation. The cardinality trigger must not lock the AttributeValue row before the parent chain. Preserve existing trigger names and all current integrity checks.

**Required focused proof:** one independent-connection PostgreSQL 18 schedule for MODEL-scope direct INSERT into AttributeValueChoice, observing the real wait and proving the direct writer waits on the parent revision before acquiring the value row. Source-review PRODUCT, VARIANT, and DELETE branches. The existing Run #32 typed-value test is not a substitute and must not be repeated.

This is an additional direct-DML blocker; it does not alter the existing 12-row service-level schedule matrix. C8.1 remains **OPEN / BLOCKING** and C8.2 remains blocked. The audit is source/migration review only, not live PostgreSQL catalog introspection or Runtime effective-privilege proof.


### 10.1. Implementation and evidence update — 2026-12-05

Migration 0049 implements the parent-first correction for both AttributeValueChoice trigger functions. The cardinality trigger now acquires CategoryRevision → ProductRevision → dependent owner revision → AttributeValue before counting existing selections. The integrity trigger independently follows and revalidates the same chain for INSERT/DELETE. Existing trigger names, attachments, and choice-integrity rules remain.

The focused MODEL direct-INSERT schedule passed in Actions run [#33](https://github.com/reza-7367/pinmarket-product/actions/runs/47562430745), tested commit `b8612055aaec9b1ddf7fed9a42b408d5801f6904`, PostgreSQL 18.6 / PostGIS 3.6.4: **1 test, 4.256s, OK**. The exact tested migration and test blobs are integrated unchanged into the active branch. PRODUCT, VARIANT, and DELETE branches were source-reviewed only; do not overstate the result as a global trigger proof.

This closes the AttributeValueChoice finding at the tested schedule scope only. Continue the actual-schema implicit-wait inventory and then the signed verifier / non-owner Runtime gate. C8.1 remains **OPEN / BLOCKING**; C8.2 remains blocked.


## 2026-12-05 — Final C8.1 gate disposition

The C8.1 investigation checkpoint is complete, but the gate is **NO-GO: OPEN / BLOCKING**. This is not an acceptance of residual risk. The final exit-criteria assessment is in `docs/reports/CATALOG_C8_1_FINAL_GATE_DISPOSITION_2026-12-05.md`.

The older PostgreSQL catalog inventory is useful evidence of the disposable migrated schema at that checkpoint, including the 171 deferred Catalog/Measurement FKs and 45 partial unique indexes. It must not be treated as a refreshed inventory of the final schema after migrations 0048/0049, nor as evidence of the target Runtime grants. The current service-level PASS matrix and MODEL-only direct-DML proofs remain valid within their scopes. The global FK/key-share/deferred/unique-index/trigger/sequence wait graph, complete per-object direct-DML dispositions, actual-schema signed verifier operations, and effective non-owner Runtime privilege proof remain open.

Do not add more tests just to increase the count. The next test batch must be derived from the refreshed final-schema inventory and a specific unresolved wait edge. Row 6 and row 12 cannot be accepted until the verifier and actual Runtime prerequisites exist. C8.2 remains blocked.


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