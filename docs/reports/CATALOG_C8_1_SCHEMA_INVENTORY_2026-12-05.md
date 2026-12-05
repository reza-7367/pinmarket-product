# C8.1 Post-0049 PostgreSQL Schema Inventory — 2026-12-05

## Result

**Disposable migration-derived schema inventory: PASS.**  
**Actual target Runtime database inventory: NOT PROVEN.**  
**C8.1: remains OPEN / BLOCKING.**

The repository's current Catalog and Measurement migration state was applied from scratch to a disposable PostgreSQL 18.6 / PostGIS 3.6.4 database. The migration connection was verified by the existing migration wrapper as `session_user=pinmarket_migrator`, `current_user=pinmarket_owner`. All Catalog migrations `0001`–`0049` and Measurement migrations `0001`–`0004` were applied successfully, including 0048 and 0049.

## Reproducible CI evidence

- Workflow: [C8.1 PostgreSQL Schema Inventory](https://github.com/reza-7367/pinmarket-product/actions/runs/47565654137)
- Run ID: `47565654137`
- Tested commit: `3771cbedfc34bd687a41a3d0b48ccfbe3939498c`
- Temporary branch: `catalog-inventory-run/c8-1-post-0049-retry`
- Environment: PostgreSQL `18.6`, PostGIS `3.6.4`
- Result: all migration, inventory capture, and artifact upload steps passed.
- Artifact: `c8-1-postgresql-schema-inventory-3771cbedfc34bd687a41a3d0b48ccfbe3939498c`
- Artifact ID: `15952370356`
- SHA-256: `49add7be34e28de8baefd022397500ec9997a719f4f0bc5f9c4c02ef9b48b178`
- [Artifact page](https://github.com/reza-7367/pinmarket-product/actions/runs/47565654137/artifacts/15952370356)

The artifact contains the migration manifest and four read-only inventory captures: Runtime login, Migrator login, Owner role, and Verifier role. The inventory query now includes sequence definitions/ownership dependencies and the full definitions of attached trigger functions, in addition to constraints, foreign keys, indexes, trigger attachments, role memberships, ownership, ACLs, effective privileges, and default privileges.

The first attempt stopped only because the workflow's shell prelude emitted a literal `\\n` before `SET ROLE`. That workflow formatting issue was corrected; the successful retry completed every step and uploaded the artifact. No migration or application code was changed to obtain the successful run.

## Frozen Catalog + Measurement object counts

The following counts are filtered to the 49 Catalog/Measurement tables and their related objects in schema `public`:

| Object | Count | Detail |
|---|---:|---|
| Tables | 49 | Catalog and Measurement |
| Foreign keys | 171 | All 171 deferrable, initially deferred, and validated |
| FK actions | 171 | `NO ACTION` on update and delete |
| Unique / primary / exclusion indexes | 134 | No exclusion index found |
| Partial unique indexes | 45 | Included in the 134 index count |
| Constraints | 648 | 171 FK, 40 unique, 49 primary, 285 not-null, 98 check, 5 constraint-trigger |
| Non-internal triggers | 123 | All enabled in origin mode |
| Attached trigger functions | 88 | Function definitions captured |
| Sequences | 49 | 46 Catalog, 3 Measurement |
| Catalog/Measurement functions | 93 | All SECURITY INVOKER; all currently have effective EXECUTE through PUBLIC |

For scope transparency, the same inventory query also captured the wider `public` schema: 86 tables, 216 foreign keys, 191 unique/primary/exclusion indexes (47 partial), 993 constraints, 126 non-internal triggers, 79 sequences, and 872 functions. The C8.1 lock-graph analysis must use the Catalog/Measurement-filtered counts above and must not mix them with whole-schema totals.

## Disposable role and privilege observations

All four inventory sessions reported `transaction_read_only=on`.

- Runtime: `session_user=current_user=pinmarket_runtime`. On the 49 Catalog/Measurement tables it had no effective SELECT/INSERT/UPDATE/DELETE/TRUNCATE/REFERENCES/TRIGGER/MAINTAIN privilege, and no USAGE/SELECT/UPDATE privilege on their 49 sequences. It could use the `public` schema but could not create in it.
- Migrator: login identity was `pinmarket_migrator`; the role has SET membership in `pinmarket_owner`. The separate inventory connection did not SET ROLE to Owner.
- Owner: `session_user=postgres`, `current_user=pinmarket_owner`; all 49 tables and 49 sequences were owned/effectively writable by Owner.
- Verifier: `session_user=postgres`, `current_user=pinmarket_verifier`; no direct table or sequence privileges were present.
- No per-schema default-privilege rows were present in this disposable database.
- All 93 Catalog/Measurement functions were effectively executable by Runtime through the PostgreSQL default PUBLIC EXECUTE grant; none was SECURITY DEFINER. The 88 trigger-attached functions are not thereby proven callable as ordinary SQL functions. The remaining callable functions and the required least-privilege EXECUTE policy must be classified before any Runtime grant design is accepted.

These are observations about the disposable proof roles created by this workflow. They are **not** the actual target Runtime login, production grants, or a final deployable grant matrix. The workflow did not provision production verifier DDL, keys, grants, or application credentials.

## Reconciliation with the historical inventory

The prior C8.1 disposition recorded 74 sequences without a sufficiently explicit scope in that summary. This run finds 49 Catalog/Measurement sequences and 79 sequences across the entire `public` schema. The historical 74 value therefore does not reconcile to either current scope. Do not carry it forward as a frozen count; preserve this discrepancy for reconciliation against the original inventory query/output. The FK, unique-index, partial-index, and trigger counts for Catalog/Measurement reproduce the previously recorded 171 / 134 / 45 / 123 values.

## What this proves — and does not prove

**Proved:** the exact current repository migration set through Catalog 0049 and Measurement 0004 can create the disposable PostgreSQL 18 schema under the migrator-to-owner boundary; the expanded read-only inventory query executes successfully under all four intended proof identities; and the resulting object inventory is preserved as a CI artifact.

**Not proved:** the state of any existing development/staging/production database; actual target Runtime role attributes, memberships, ACLs or effective grants; positive ordinary Django workflows under the final Runtime grants; global FK/key-share, deferred-commit, unique-index, trigger and sequence wait-graph closure; or signed verifier acceptance.

No production database, credential, key, role, grant, deployment, or application data was accessed or changed.

## Next authorized action

Use this exact post-0049 object inventory as the input to the next C8.1 item: complete the concrete FK/key-share, deferred-constraint, unique/partial-index, trigger, and sequence wait-for reconciliation. Add only independent-connection schedules for specific unresolved edges; do not rerun the already-passing service schedule matrix or the 0048/0049 focused INSERT proofs. Keep C8.2 blocked.
