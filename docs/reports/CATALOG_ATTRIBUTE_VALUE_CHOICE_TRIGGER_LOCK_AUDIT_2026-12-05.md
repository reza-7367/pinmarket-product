# Catalog AttributeValueChoice Trigger Lock-Order Audit

**Date:** 2026-12-05  
**Branch:** `feature/f1-provisioning-installer`  
**Source checkpoint:** `3bcdd8caccc495329402b67db1fd5c6db4a7aae9`  
**Disposition:** **C8.1 OPEN / BLOCKING — new direct-DML lock-order finding**  
**Audit type:** Read-only source/migration review. No application code, migration, test, database, role, or grant was changed or executed in this audit batch.

## 1. Finding

The direct-DML lock-order correction in migration 0048 covers the three typed attribute-value owner tables, but it does not cover the separate `AttributeValueChoice` write path.

Two database triggers participate in an `AttributeValueChoice` INSERT:

1. `catalog_attribute_value_choice_cardinality_guard`, installed by migration 0032, is a BEFORE INSERT trigger. Its function `catalog_attribute_value_choice_cardinality_guard_fn()` first locks the referenced `catalog_*attributevalue` row with `FOR UPDATE`, then counts existing selections.
2. `catalog_attribute_value_choice_integrity_guard`, installed by migration 0009, is also a BEFORE INSERT/UPDATE/DELETE trigger. Its function `catalog_attribute_value_choice_integrity_guard_fn()` subsequently locks the value row together with its owner revision(s) using joined `FOR UPDATE OF v, r`, `FOR UPDATE OF v, mr, pr`, or `FOR UPDATE OF v, vr, pr`. It then locks the CategoryRevision with `FOR SHARE`.

PostgreSQL fires same-kind triggers in alphabetical name order. The cardinality trigger name sorts before the integrity trigger name, so the effective INSERT prefix is value row first, followed by the joined owner-revision locks, and then CategoryRevision. This is the reverse of the established application/publication parent-first order.

The supported service path in `catalog/services/attribute_values.py::set_attribute_value_choices()` first calls `_lock_attribute_owner_revision_chain()`, which acquires:

- PRODUCT: CategoryRevision → ProductRevision → ProductAttributeValue
- MODEL: CategoryRevision → ProductRevision → ProductModelRevision → ProductModelAttributeValue
- VARIANT: CategoryRevision → ProductRevision → ProductVariantRevision → ProductVariantAttributeValue

It then performs the final permission check and locks the value row before replacing selections.

## 2. Concrete wait-cycle scenario

A direct SQL INSERT can enter the cardinality trigger and lock an existing AttributeValue row. The following integrity trigger can then wait for a ProductRevision/ModelRevision/VariantRevision lock.

Concurrently, the supported service can already hold that parent-first revision chain and then wait for the same AttributeValue row.

That yields the candidate cycle:

`Service: parent revision(s) held → waits for AttributeValue`  
`Direct DML: AttributeValue held → waits for parent revision(s)`

This is a source-proven lock-order inversion. It is **not** represented as a reproduced PostgreSQL deadlock in this audit; no concurrency schedule was run here.

The DELETE branch of the integrity trigger has the same joined value/owner lock pattern and subsequently checks the CategoryRevision ordering boundary. It is also in scope for the correction, although the cardinality trigger only participates in INSERT.

## 3. Why prior evidence does not close this finding

- Migration 0048 redefines `catalog_attribute_value_integrity_guard_fn()` for Product/Model/Variant attribute-value rows. It does not redefine either AttributeValueChoice trigger function.
- Actions run #32 / #47561078279 tests only direct MODEL-scope INSERT into `ProductModelAttributeValue`; it does not insert into `catalog_attributevaluechoice`.
- Existing service-level choice tests establish application behavior, not the lock order of the database triggers under direct DML.
- Therefore this is a distinct uncovered trigger path. Do not repeat Run #32 as a substitute.

## 4. Required correction batch

Create a forward-only Catalog migration (next migration number after 0048) that redefines both trigger functions without rewriting historical migrations:

1. `catalog_attribute_value_choice_cardinality_guard_fn()`
2. `catalog_attribute_value_choice_integrity_guard_fn()`

For each INSERT/UPDATE/DELETE branch that touches an owner, discover IDs without retaining row locks, then lock and revalidate in this order:

- PRODUCT: CategoryRevision → ProductRevision → ProductAttributeValue
- MODEL: CategoryRevision → ProductRevision → ProductModelRevision → ProductModelAttributeValue
- VARIANT: CategoryRevision → ProductRevision → ProductVariantRevision → ProductVariantAttributeValue

The cardinality function must not lock the value row before the owner chain. It should acquire the value row only after the parent locks, then count existing selections. The integrity function must independently preserve the same parent-first protocol for its INSERT/UPDATE/DELETE branches, revalidate every parent/category pin after locking, and retain all current scope, publication, active-choice, effective-category-configuration, and restricted-choice checks.

The functions may reacquire locks already held by the preceding trigger; this is safe within the same transaction, provided both functions preserve the same order. Keep the existing trigger names and trigger attachment points.

## 5. Focused verification required

Add one independent-connection PostgreSQL schedule for MODEL-scope direct INSERT into `AttributeValueChoice`:

- Transaction A holds ProductRevision, then attempts ModelRevision and the existing ProductModelAttributeValue row, matching the parent-first application/publication prefix.
- Transaction B performs direct INSERT into `AttributeValueChoice` for that existing value.
- Observe the actual PostgreSQL lock wait through `pg_stat_activity` or equivalent.
- Assert that Transaction B waits on the parent revision before it has acquired the value row, Transaction A completes, and the direct INSERT then completes.
- Use bounded `lock_timeout`, deterministic barriers, worker termination checks, and final persisted-selection assertions.
- Run only this exact test on the existing isolated PostgreSQL 18.6 / PostGIS 3.6.4 Actions path. Do not repeat the Full Suite or prior passing schedules.

Source-review the PRODUCT and VARIANT branches and the DELETE branch after the correction. If the test exposes another distinct edge, isolate it rather than broadening to unrelated regression suites.

## 6. Evidence boundary and remaining C8.1 gates

This audit is limited to source and migration definitions. It is not a live PostgreSQL catalog inspection and does not establish the deployed database's actual trigger inventory, effective FK/key-share waits, deferred-constraint behavior, unique-index waits, sequence behavior, or effective privileges under a non-owner Runtime login.

C8.1 remains **OPEN / BLOCKING**. The AttributeValueChoice trigger inversion is an additional direct-DML blocker. The existing C8.1 row matrix and all prior PASS evidence remain unchanged. Rows 6 and 12 remain blocked by their documented verifier/Runtime prerequisites. C8.2 must not start.


## 7. Correction and focused verification follow-up — 2026-12-05

The required correction was implemented in `catalog/migrations/0049_attribute_value_choice_trigger_lock_order.py`. Both the cardinality and integrity trigger functions now acquire/revalidate CategoryRevision → ProductRevision → dependent Model/Variant revision → AttributeValue. The cardinality trigger no longer locks the value row first. Existing trigger names and validation rules were preserved, and reverse SQL restores the prior function bodies.

The targeted test `catalog.test_attribute_trigger_lock_order.CatalogAttributeTriggerLockOrderTests.test_direct_model_choice_insert_obeys_parent_first_lock_order` passed in GitHub Actions [run #33](https://github.com/reza-7367/pinmarket-product/actions/runs/47562430745), tested isolated commit `b8612055aaec9b1ddf7fed9a42b408d5801f6904`: PostgreSQL 18.6 / PostGIS 3.6.4, **1 test, 4.256s, OK**. Django checks and `makemigrations --check --dry-run` passed; the existing non-fatal GDAL 3.8.4 `gis.W001` warning remained. Full Catalog/Measurement regression and Full Suite were skipped.

The tested migration and test blobs (`256809c6c775c0377ac81cae87f8a7100ee38cdd`, `def96b12ca7d9c02c643c0ee3b9d608e30383c79`) were integrated unchanged into active branch `feature/f1-provisioning-installer` (code integration commit `d58e3836349a3a2d32ff7a59ecc9df68264b80d4`). This proof executes MODEL-scope direct INSERT only. PRODUCT, VARIANT, and DELETE branches were source-reviewed, not separately scheduled. The finding is closed at this focused tested scope; the global C8.1 lock graph and Runtime/verifier gates remain open.
