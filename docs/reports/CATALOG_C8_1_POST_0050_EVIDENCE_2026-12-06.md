# C8.1 Post-0050 Evidence Reconciliation — 2026-12-06

## Disposition

**Repository-derived PostgreSQL inventory through Catalog 0050: captured successfully in a disposable CI database. C8.1 remains OPEN / BLOCKING. C8.2 remains blocked.**

This record supersedes the prior post-0049 inventory checkpoint only for the repository migration snapshot described below. It does not replace the final C8.1 NO-GO decision or claim an actual target database/runtime proof.

## Exact CI evidence

- Workflow: [C8.1 PostgreSQL Schema Inventory](https://github.com/reza-7367/pinmarket-product/actions/runs/47568479854)
- Run ID: `47568479854`
- Artifact ID: `15952798672`
- Tested migration snapshot commit recorded in artifact manifest: `697fba3b74f327975cf08e0a636302e10a5e3ece`
- PostgreSQL: `18.6` (Debian 18.6-1.pgdg13+2)
- PostGIS: `3.6.4`
- Catalog migrations: `0001`–`0050`, including `0050_product_category_assignment_lock_order`
- Measurement migrations: `0001`–`0004`
- All migrations were applied from an empty disposable database through the migrator-to-owner migration boundary.
- The artifact contains the manifest and read-only captures under Runtime, Migrator, Owner, and Verifier identities.

## Runtime identity observations from the artifact

The Runtime capture reports:

- `session_user=current_user=pinmarket_runtime`; the transaction was read-only for inventory capture.
- The role is LOGIN, not SUPERUSER, and has no CREATEDB, CREATEROLE, REPLICATION, or BYPASSRLS attributes.
- It can CONNECT to the disposable database and has schema USAGE, but cannot CREATE in the schema.
- The capture shows no effective SELECT/INSERT/UPDATE/DELETE/TRUNCATE/REFERENCES/TRIGGER/MAINTAIN privilege on the captured public tables, and no USAGE/SELECT/UPDATE privilege on the captured public sequences.
- No default-privilege rows were captured.
- Function ACL output contains PUBLIC EXECUTE entries. The 0050 capture must not be described as proving a Runtime-specific EXECUTE grant or a final fixed-Verifier allowlist. Catalog/Measurement routines are SECURITY INVOKER in the earlier filtered inventory; PUBLIC EXECUTE therefore remains a separate privilege-surface concern to classify, not evidence that the intended verifier boundary is complete.

These are synthetic CI principals and grants, not a target deployment's actual login, membership, ACLs, or successful application workflow. No production credentials, keys, roles, grants, or database were accessed or changed.

## Relationship to the previous inventory

The prior post-0049 inventory record remains valid for its exact tested migration snapshot and object counts. The new artifact proves that the migration set including 0050 also applies and that the inventory capture executes after it. This reconciliation does **not** silently carry forward post-0049 object counts as newly recalculated post-0050 counts. The artifact is the source for any subsequent exact post-0050 object-count extraction.

## What changed in the code/test evidence before this capture

- Migration `0050_product_category_assignment_lock_order` changes the TRANSFER assignment trigger to acquire sorted Category endpoint locks, then Product, then the transfer aggregate; it re-reads and validates the transfer identity after acquiring the locks.
- Focused two-connection test passed: [Actions run 47568137455](https://github.com/reza-7367/pinmarket-product/actions/runs/47568137455), test `CategoryTransferAssignmentTriggerLockOrderTests.test_transfer_assignment_trigger_waits_for_product_before_locking_transfer`, 1 test, OK. The test branch was disposable and based on the active branch code; this is not a claim that the test ran directly on the active branch.
- Five existing partial-unique-index concurrency tests passed: [Actions run 47568363254](https://github.com/reza-7367/pinmarket-product/actions/runs/47568363254), 5 tests, OK. These were likewise executed on an isolated test branch, not directly on the active branch.
- The inventory workflow itself passed on its isolated inventory branch after applying migration 0050.

## Remaining C8.1 blockers

1. Complete the concrete implicit-wait reconciliation for all Catalog/Measurement FKs and deferred checks, unique/partial indexes, trigger chains, sequences, and transaction-end behavior. Derive additional schedules only from specific unresolved edges.
2. Freeze per-object Runtime DML/DDL/EXECUTE dispositions, including the PUBLIC EXECUTE surface; do not infer an acceptable grant design from the synthetic zero-table-DML harness.
3. Complete the actual-schema fixed verifier contract and prerequisites: operation 1, signed Scope operations 4/5, signer/Actor binding, replay/atomicity/rollback, and owner/migrator-only bootstrap.
4. Prove negative direct-DML and positive ordinary-workflow behavior under the intended non-owner Runtime login and exact grant model.
5. Only then revisit blocked schedule rows 6 and 12 and issue a formal C8.1 gate decision.

## Authorization boundary

No C8.2 Category Transfer Django adapter/service implementation, production verifier DDL, production grant change, signing-key provisioning, deployment, or merge is authorized by this evidence. Preserve C8.1 as **OPEN / BLOCKING — NO-GO**.


## 2026-12-06 — Post-0050 filtered object counts and first FK graph pass

The Runtime inventory artifact was parsed by object scope. Catalog + Measurement totals through migration 0050 are: **49 tables; 171 validated DEFERRABLE INITIALLY DEFERRED FKs (all NO ACTION on UPDATE/DELETE); 134 unique/primary/exclusion indexes (45 partial unique); 648 constraints; 123 enabled non-internal triggers (117 on Catalog tables, 6 on Measurement tables); 88 distinct attached Catalog/Measurement trigger functions; 49 sequences; and 93 Catalog/Measurement routines with effective EXECUTE under the synthetic Runtime identity, all SECURITY INVOKER.** Whole-public-schema totals must remain separate (216 FKs, 191 unique/primary/exclusion indexes with 47 partial, 993 constraints, 126 triggers, 79 sequences, 872 PUBLIC EXECUTE ACL entries).

A source/target FK graph over the 171 Catalog/Measurement-source edges has 11 non-trivial strongly connected components, including the identity↔revision pairs for Category, Product, Model, Variant, AttributeDefinition, AttributeChoice, Brand, ProductRelationship, VariantPackage and MeasurementUnit, plus GTINAssignment↔GTINChangeRequest. CategoryRevision parent and GTINAssignment supersedes each add a self-reference. These are referential-dependency SCCs, not proof of deadlock cycles; all 171 constraints are initially deferred, so commit-time key-share/constraint-trigger timing must be analyzed explicitly.

Two inbound cross-domain FKs from Commerce tables into Catalog identities are present and must not be omitted: commerce_commercialpackage.variant_package_id → catalog_variantpackage.id and commerce_storeproduct.product_variant_id → catalog_productvariant.id (both deferred, NO ACTION). The full graph findings and bounded next analysis are recorded in docs/reports/CATALOG_C8_1_POST_0050_LOCK_GRAPH_INVENTORY_2026-12-06.md.

The 93 Catalog/Measurement routines are effectively executable by synthetic Runtime because of PUBLIC EXECUTE ACLs; this is not an explicit Runtime grant or fixed Verifier allowlist. 88 are trigger functions; the remaining helper functions need separate classification. Runtime still has no effective table or sequence privileges in the harness, so positive ordinary Django workflow compatibility is unproven. Do not treat this as a deployable grant model.

No new concurrency test was run in this structural pass. C8.1 remains OPEN / BLOCKING — NO-GO; C8.2 remains blocked.