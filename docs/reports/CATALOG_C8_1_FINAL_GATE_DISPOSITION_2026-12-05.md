> **Canonical location:** docs/reports/CATALOG_C8_1_FINAL_GATE_DISPOSITION_2026-12-05.md. The former root path is retained as a compatibility pointer.

# C8.1 Final Gate Disposition — 2026-12-05

## Decision

**C8.1 is NOT ACCEPTED. Status remains OPEN / BLOCKING. C8.2 must not start.**

The current audit/reconciliation pass is concluded: all available repository evidence has been reviewed and the remaining exit criteria are identified. This is a definitive NO-GO gate decision, not a request to repeat already-passing tests and not a claim that every possible database schedule has been exhausted.

The user asked to finish the investigation and determine whether the project can leave C8.1. The answer is that the evidence does not support acceptance. Reclassifying the gate as PASS merely to advance the roadmap would waive explicit security and database-correctness requirements without evidence.

## Active source checkpoint

- Repository: `reza-7367/pinmarket-product`
- Branch: `feature/f1-provisioning-installer`
- Reviewed source HEAD before this disposition: `e40a140b03e41090842886e068d3d78cfd5fceab`
- The previous code changes (migrations 0048/0049 and their focused tests) remain in place.
- No production database, credentials, keys, grants, deployment, or live Runtime identity were accessed or changed for this decision.

## Exit-criteria assessment

| C8.1 exit criterion | Evidence found | Verdict |
|---|---|---|
| Exhaustive current-schema inventory of FK/deferrability/actions, unique indexes, sequences, triggers, owners, memberships and effective privileges | A PostgreSQL 18 disposable migrated-schema inventory exists (historically recorded as 171 deferred Catalog/Measurement FKs, 134 unique/primary indexes, 45 partial unique indexes, 123 non-internal triggers and 74 sequences). It validates the inventory harness, but it is not a refreshed inventory of the final post-0048/0049 schema or an inventory of an actual target Runtime database. | **PARTIAL — not accepted** |
| Explicit Runtime DML/DDL/EXECUTE disposition for every protected and trigger-sensitive table/function/sequence | The disposable harness proves selected protected-table denials and synthetic role separation. It does not prove the complete per-object disposition or successful ordinary Django workflows under the final least-privilege Runtime model. The harness itself documents proof-only grants and a blanket read-only candidate that is not a deployable grant design. | **OPEN** |
| Independent-connection schedules for remaining unique-index, deferred-FK, trigger and cross-service wait edges, including Category Transfer and Scope-create races | The existing service-level matrix has its recorded PASS and scoped structural closures. Migrations 0048/0049 add focused MODEL direct-DML INSERT proofs. PRODUCT/VARIANT/DELETE trigger branches are source-reviewed only; the complete 171-FK/unique-index/trigger wait graph and commit-time schedules are not established. Category Transfer row 6 remains blocked. | **OPEN / PARTIAL** |
| Tests under the actual intended non-owner Runtime identity prove direct DML denied and only exact fixed verifier API executable | No actual target Runtime login/grant state was tested. The disposable `pinmarket_runtime` is synthetic. The actual-schema signed verifier is not complete: generic event operation 1, signed CATEGORY/ENTITY Scope-create operations 4/5, and owner/migrator bootstrap boundary remain open. | **OPEN — CRITICAL** |
| No unresolved deadlock cycle or privilege path bypassing the intended write boundary | Candidate lock inversions were found and corrected in focused scopes, but the global implicit-wait graph and complete direct-DML/privilege boundary are unproven. | **NOT DEMONSTRATED** |

## What is genuinely closed

Preserve, do not repeat without a relevant code/schema change:

- Service-level schedules recorded PASS for rows 2, 4, 5, 7, 8, 10 and 11.
- Rows 1, 3 and 9 have their documented scoped structural closures.
- The separate low-level Scope unique-index conflict proof remains distinct from the service-level row-8 race.
- Migration 0048's MODEL typed-AttributeValue direct INSERT schedule passed in Actions run #32.
- Migration 0049's MODEL AttributeValueChoice direct INSERT schedule passed in Actions run #33.
- Django checks and `makemigrations --check --dry-run` passed in the cited focused runs.

These are scoped proofs. They do not add up to a global actual-schema or actual-Runtime acceptance proof.

## Remaining blockers — finite, explicit list

1. **Refresh and freeze the schema inventory** after migrations 0048/0049 against the exact final Catalog + Measurement migration set. Record all FK deferrability/actions, unique/exclusion indexes, sequences, trigger functions/attachments, owners, role memberships, PUBLIC/default ACLs and effective privileges.
2. **Complete the lock/wait reconciliation** for the inventoried FK/key-share, deferred constraint, partial unique-index, sequence and trigger interactions. Add only the missing independent-connection schedules that correspond to a concrete unresolved edge; include transaction-end commit/rollback behavior. Do not rerun the already-passing matrix.
3. **Complete direct-DML dispositions** for every trigger-sensitive table and routine. Source review alone is insufficient where the intended Runtime privilege or a database trigger is part of the safety boundary.
4. **Finish the real-schema verifier contract and implementation prerequisites:** generic semantic Audit/Outbox operation 1; signed CATEGORY/ENTITY Scope-create operations 4/5; fixed operation allowlist; signer/Actor binding; replay/atomicity/rollback; owner/migrator-only bootstrap. Keep Outbox delivery disabled.
5. **Prove the effective non-owner Runtime boundary** under the intended login and final grant model: direct ORM/raw-SQL denials for every protected path, successful ordinary allowed workflows, and EXECUTE only on the exact fixed verifier routines. Do not use the synthetic harness as a substitute.
6. **Then** run the remaining justified adversarial schedules, including row 6 and row 12 when their verifier/Runtime prerequisites exist, and record a final gate review.

## What this decision authorizes

- The C8.1 investigation checkpoint is complete and its outcome is recorded as **NO-GO**.
- Work may proceed only on the bounded C8.1 closure items above.
- No C8.2 Category Transfer Django adapter/service implementation, production verifier DDL, production role/grant change, key provisioning, deployment or merge is authorized by this disposition.
- C8.2 remains blocked until C8.1 is formally accepted and its separate verifier/Actor-binding prerequisites are satisfied.

## Final conclusion

The project has made substantial progress and the focused tests are valuable. But C8.1's defining purpose is to prove the *global* database wait graph and the *actual* least-privilege Runtime boundary. Neither has been demonstrated end-to-end. Therefore the honest and technically defensible decision is **C8.1 OPEN / BLOCKING — NO-GO**, with the current audit concluded and the remaining closure work explicitly bounded above.


## 2026-12-05 — Post-0049 schema inventory refresh

**Disposable migration-derived inventory: PASS. Actual target Runtime database inventory: NOT PROVEN. C8.1 remains OPEN / BLOCKING.**

The new detailed record is `./CATALOG_C8_1_SCHEMA_INVENTORY_2026-12-05.md`. The dedicated PostgreSQL 18.6 / PostGIS 3.6.4 Actions run [47565654137](https://github.com/reza-7367/pinmarket-product/actions/runs/47565654137) applied Catalog migrations 0001–0049 and Measurement migrations 0001–0004 from an empty disposable database using the migrator → owner boundary. It captured read-only inventories under Runtime, Migrator, Owner and Verifier and uploaded artifact `15952370356` (SHA-256 `49add7be34e28de8baefd022397500ec9997a719f4f0bc5f9c4c02ef9b48b178`).

Catalog + Measurement counts: 49 tables; 171 validated, deferrable, initially deferred FKs; 134 unique/primary indexes including 45 partial unique indexes; 49 sequences (46 Catalog, 3 Measurement); 648 constraints; 123 enabled non-internal triggers; 88 attached trigger functions; and 93 functions with effective PUBLIC EXECUTE (all SECURITY INVOKER). The wider public schema totals are distinct and are documented separately in the inventory report.

The old summary's 74-sequence figure does not reconcile: this run finds 49 Catalog/Measurement sequences and 79 across all public schemas. Preserve this as an explicit historical-count discrepancy; do not silently reuse 74.

The inventory is a fresh, migration-derived disposable baseline only. It does not establish any existing target database's actual Runtime identity or final grants. The inventory refresh therefore closes the repository-schema capture subtask, not C8.1's actual-Runtime exit criterion. The next authorized item is the concrete global wait-graph reconciliation using this exact inventory. Do not repeat completed service schedules or 0048/0049 focused proofs. C8.2 remains blocked.


## 2026-12-06 — Post-0050 C8.1 evidence reconciliation

**Repository-derived inventory through Catalog 0050: PASS in disposable PostgreSQL CI only. C8.1 remains OPEN / BLOCKING — NO-GO; C8.2 remains blocked.** See `./CATALOG_C8_1_POST_0050_EVIDENCE_2026-12-06.md`.

The PostgreSQL 18.6 / PostGIS 3.6.4 inventory workflow [47568479854](https://github.com/reza-7367/pinmarket-product/actions/runs/47568479854), artifact `15952798672`, applied Catalog migrations 0001–0050 and Measurement 0001–0004 from an empty disposable database. Its manifest identifies migration snapshot `697fba3b74f327975cf08e0a636302e10a5e3ece`. It captured read-only inventories under Runtime, Migrator, Owner, and Verifier identities. This supersedes the prior post-0049 checkpoint only for migration-application/inventory-capture freshness; post-0049 counts are not silently restated as newly recalculated post-0050 counts.

The synthetic Runtime can CONNECT and has schema USAGE but has no effective table DML/SELECT or sequence privileges in this harness. The function ACL capture includes PUBLIC EXECUTE; this is not a Runtime-specific grant nor proof of a fixed verifier allowlist. These synthetic grants do not prove actual target Runtime identity or successful ordinary Django workflows. No production role/grant/key/database was accessed or changed.

Migration 0050 and its focused trigger lock-order test are recorded separately: [run 47568137455](https://github.com/reza-7367/pinmarket-product/actions/runs/47568137455), 1 test, OK. Five partial-unique concurrency tests passed in [run 47568363254](https://github.com/reza-7367/pinmarket-product/actions/runs/47568363254), 5 tests, OK. Both test runs used isolated disposable branches based on the active-branch code, not the active branch itself. Preserve this scope distinction.

**Next authorized action:** use the captured post-0050 artifact and migration source to complete concrete FK/key-share/deferred/unique-index/trigger/sequence wait reconciliation and per-object privilege classification. Keep C8.2 blocked; do not broaden Runtime grants to make the synthetic harness pass.


## 2026-12-06 — Post-0050 filtered object counts and first FK graph pass

The Runtime inventory artifact was parsed by object scope. Catalog + Measurement totals through migration 0050 are: **49 tables; 171 validated DEFERRABLE INITIALLY DEFERRED FKs (all NO ACTION on UPDATE/DELETE); 134 unique/primary/exclusion indexes (45 partial unique); 648 constraints; 123 enabled non-internal triggers (117 on Catalog tables, 6 on Measurement tables); 88 distinct attached Catalog/Measurement trigger functions; 49 sequences; and 93 Catalog/Measurement routines with effective EXECUTE under the synthetic Runtime identity, all SECURITY INVOKER.** Whole-public-schema totals must remain separate (216 FKs, 191 unique/primary/exclusion indexes with 47 partial, 993 constraints, 126 triggers, 79 sequences, 872 PUBLIC EXECUTE ACL entries).

A source/target FK graph over the 171 Catalog/Measurement-source edges has 11 non-trivial strongly connected components, including the identity↔revision pairs for Category, Product, Model, Variant, AttributeDefinition, AttributeChoice, Brand, ProductRelationship, VariantPackage and MeasurementUnit, plus GTINAssignment↔GTINChangeRequest. CategoryRevision parent and GTINAssignment supersedes each add a self-reference. These are referential-dependency SCCs, not proof of deadlock cycles; all 171 constraints are initially deferred, so commit-time key-share/constraint-trigger timing must be analyzed explicitly.

Two inbound cross-domain FKs from Commerce tables into Catalog identities are present and must not be omitted: commerce_commercialpackage.variant_package_id → catalog_variantpackage.id and commerce_storeproduct.product_variant_id → catalog_productvariant.id (both deferred, NO ACTION). The full graph findings and bounded next analysis are recorded in ./CATALOG_C8_1_POST_0050_LOCK_GRAPH_INVENTORY_2026-12-06.md.

The 93 Catalog/Measurement routines are effectively executable by synthetic Runtime because of PUBLIC EXECUTE ACLs; this is not an explicit Runtime grant or fixed Verifier allowlist. 88 are trigger functions; the remaining helper functions need separate classification. Runtime still has no effective table or sequence privileges in the harness, so positive ordinary Django workflow compatibility is unproven. Do not treat this as a deployable grant model.

No new concurrency test was run in this structural pass. C8.1 remains OPEN / BLOCKING — NO-GO; C8.2 remains blocked.