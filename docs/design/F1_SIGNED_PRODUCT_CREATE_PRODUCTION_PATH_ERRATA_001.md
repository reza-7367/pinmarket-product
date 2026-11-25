# Errata 001 — F1 Signed Product Create Production Path (frozen design v4.1)

**Applies to:** `docs/design/F1_SIGNED_PRODUCT_CREATE_PRODUCTION_PATH.md`, frozen at commit
`155e17b5a11e3efca8bbdbb4d701b4b27b605cb5`.
**Status:** the frozen document is intentionally left unchanged. This file is the authoritative correction.

## E-001 — §10.1: location of the effective history insert-guard definition

**Frozen text (§10.1):** "the current definition of `catalog_product_category_assignment_insert_guard_fn` is in
migration 0039 (line ~289), which replaces the 0038 definition with `CREATE OR REPLACE`".

**Correction.** The definition at about line 289 of
`catalog/migrations/0039_product_category_transfer_aggregate.py` is inside the `REVERSE_SQL` constant. It only runs when
0039 is **un-applied** and restores the earlier behaviour; it is **not** the effective definition.

The effective definition is the one in the `FORWARD_SQL` constant of the same migration (about line 56). Its body is the
one whose SHA-256 is recorded in `ops/catalog_security_installer/manifest.json`
(`58145e0b8e58a106473751573f3fda655ab22b2d877d60d2186f42d76bea539f`) and which the F1 provisioning CI confirmed
against a real PostgreSQL 18 database migrated with the project's Django migrations.

**Evidence.** The first CI run of the Installer against the real migrated schema reported a body-hash mismatch for this
function when the hash had been derived from the REVERSE_SQL text; after the extractor was changed to ignore
`REVERSE_*` constants (`ops/catalog_security_installer/migration_bodies.py`), the hash matched the live database.

**Impact on the design.** None of the design conclusions change: the INITIAL branch of the effective guard still uses
plain `SELECT`s on `catalog_product` (no `FOR UPDATE`), so the history writer needs `SELECT` on `catalog_product` plus
`INSERT` on the history table. Any statement in the frozen document that says "0039 redefinition (~line 289)" must be
read as "0039 FORWARD_SQL (~line 56)".

**General rule recorded here.** Function definitions inside `REVERSE_*`/`BACKWARD_*` SQL constants of a migration are
never part of the effective schema when reasoning about, or hashing, installed objects.
