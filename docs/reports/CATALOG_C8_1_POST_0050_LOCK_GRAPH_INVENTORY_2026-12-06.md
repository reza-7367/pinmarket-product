# C8.1 Post-0050 Lock-Graph Inventory — 2026-12-06

## Scope and evidence

This is a read-only structural reconciliation of the PostgreSQL 18.6 / PostGIS 3.6.4 inventory artifact from Actions run [47568479854](https://github.com/reza-7367/pinmarket-product/actions/runs/47568479854), artifact 15952798672, migration snapshot 697fba3b74f327975cf08e0a636302e10a5e3ece. The disposable database applied Catalog 0001–0050 and Measurement 0001–0004. Counts below are derived from the captured Runtime inventory output; no live target database was queried.

## Frozen Catalog + Measurement inventory through 0050

| Object class | Count | Notes |
|---|---:|---|
| Tables | 49 | Catalog + Measurement |
| Foreign keys | 171 | All validated, DEFERRABLE INITIALLY DEFERRED |
| FK actions | 171 | NO ACTION on UPDATE and DELETE |
| Unique / primary / exclusion indexes | 134 | No exclusion index in this scope |
| Partial unique indexes | 45 | Included in the 134 |
| Constraints | 648 | Includes the 171 FKs |
| Enabled non-internal triggers | 123 | 117 Catalog-table attachments; 6 Measurement-table attachments |
| Attached trigger functions | 88 | Distinct Catalog/Measurement trigger routines |
| Sequences | 49 | Catalog + Measurement |
| Catalog/Measurement routines | 93 | Runtime effective EXECUTE is true for all 93 in the synthetic harness; none is SECURITY DEFINER |

The whole-public-schema totals are different: 216 FKs, 191 unique/primary/exclusion indexes (47 partial), 993 constraints, 126 enabled non-internal triggers, 79 sequences, and 872 PUBLIC EXECUTE ACL entries. Do not mix these totals with the Catalog/Measurement-filtered inventory.

## Cross-domain inbound FK edges

The inventory includes two FKs from non-Catalog/Measurement application tables into Catalog identities:

1. commerce_commercialpackage.variant_package_id → catalog_variantpackage.id
2. commerce_storeproduct.product_variant_id → catalog_productvariant.id

Both are DEFERRABLE INITIALLY DEFERRED with NO ACTION. These inbound edges must remain in the wait-graph scope; a Catalog-only source scan would miss the Commerce-side transaction that can hold a referenced Catalog row.

## FK dependency strongly connected components

A graph built from the 171 Catalog/Measurement-source FK edges contains 11 non-trivial strongly connected components (SCCs), counting self-referential edges:

1. catalog_attributedefinition ↔ catalog_attributedefinitionrevision
2. catalog_attributechoice ↔ catalog_attributechoicerevision
3. catalog_category ↔ catalog_categoryrevision (plus CategoryRevision's self-referential parent edge)
4. catalog_brand ↔ catalog_brandrevision
5. catalog_product ↔ catalog_productrevision
6. catalog_productmodel ↔ catalog_productmodelrevision
7. catalog_productvariant ↔ catalog_productvariantrevision
8. catalog_variantpackage ↔ catalog_variantpackagerevision
9. catalog_productrelationship ↔ catalog_productrelationshiprevision
10. measurement_measurementunit ↔ measurement_measurementunitrevision
11. catalog_gtinassignment ↔ catalog_gtinchangerequest (plus GTINAssignment's self-referential supersedes edge)

These SCCs are referential-dependency cycles, not proof of database deadlock cycles. Because all 171 FKs are initially deferred, the audit must inspect the actual transaction-end constraint-trigger/key-share behavior and the locks held before COMMIT/ROLLBACK. The SCC list is a locator for where that analysis is required, not an acceptance result.

## Runtime routine-execution surface

The inventory's function_execute_privileges section shows 93 Catalog/Measurement routines with effective EXECUTE under the synthetic Runtime identity; all are SECURITY INVOKER. The ACL capture shows PUBLIC EXECUTE entries rather than a Runtime-specific grant. Of the 93 routines, 88 are attached trigger functions; trigger-returning functions cannot be invoked as ordinary scalar functions, but the remaining callable helpers still require explicit classification. This is not the intended fixed verifier allowlist and must not be accepted as the final Runtime policy.

The synthetic Runtime still has no effective table privileges on the captured public tables and no sequence privileges. Therefore the current harness does not prove ordinary Django ORM reads/writes can operate under the intended Runtime model. Do not solve this by broad grants; first specify the permitted read/write execution architecture.

## Immediate reconciliation targets

1. For each of the 11 FK SCCs, identify the ORM/service/trigger paths that create, update, or delete both sides and whether deferred FK checks acquire key-share locks at transaction end after other row locks are held.
2. Include the two Commerce → Catalog inbound FKs in source transaction traces and inspect any direct DML/trigger effects on the referenced identities.
3. Reconcile every partial unique index with its owning write path and any IntegrityError retry/savepoint behavior. Existing five focused concurrency proofs remain PASS and must not be repeated without a distinct uncovered edge.
4. Trace sequence use (nextval/identity inserts) separately: sequence operations are not ordinary row-lock edges, but transaction ordering, ownership, and privilege requirements still need explicit disposition.
5. Classify the five non-trigger Catalog/Measurement routines separately from trigger-only functions and replace PUBLIC EXECUTE with the eventual exact fixed-function policy only after verifier design/approval.

## Disposition

This inventory narrows the global C8.1 work but does not close it. No new concurrency test was run for this report. C8.1 remains OPEN / BLOCKING — NO-GO; C8.2 remains blocked. No production role/grant/key/verifier DDL or deployment action is authorized.