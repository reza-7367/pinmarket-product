# Catalog Legacy and Migration Evidence

**Status:** Consolidated evidence index  
**Repository:** reza-7367/pinmarket-product  
**Branch:** feature/f1-provisioning-installer  
**Recorded:** 2026-12-04

This report index gathers the Catalog/Commerce-relevant legacy evidence that was previously scattered through root-level audit and migration documents. It distinguishes observed legacy facts from approved mapping decisions; no legacy row is considered migrated or approved for automatic mapping merely because it appears in an audit.

## 1. Canonical evidence documents

- [Legacy data audit results](LEGACY_DATA_AUDIT_RESULTS_2026-11-18.md) — read-only snapshot of the isolated legacy database; observed facts only.
- [Legacy Catalog row review notes](LEGACY_CATALOG_ROW_REVIEW_NOTES_v1.md) — row-level evidence triage; candidate interpretation is not approval.
- [Legacy Product to Catalog/Commerce mapping specification](LEGACY_PRODUCT_TO_CATALOG_COMMERCE_MAPPING_SPEC_v1.md) — mapping rules and migration-control requirements; not a bulk-copy instruction.
- [Catalog Product category creation and backfill audit](CATALOG_PRODUCT_CATEGORY_CREATION_AND_BACKFILL_AUDIT_v1.md) — creation-path inventory, category identity invariants, and backfill gates.
- [Catalog/Commerce migration readiness report](CATALOG_COMMERCE_MIGRATION_READINESS_v1.md) — historical readiness assessment from 2026-11-18; do not treat it as a current readiness approval.
- [Catalog protected write-path audit v2](CATALOG_PROTECTED_WRITE_PATH_AUDIT_v2.md) — later, broader audit; it supersedes the v1 audit's coverage conclusion.

## 2. Catalog-specific legacy findings retained from the former pre-migration audit

The former root PRE_MIGRATION_CODE_AUDIT contained mixed Store, Order, Cart, payment, and Catalog findings. Only the Catalog-relevant findings are retained here:

- The legacy Product row combined canonical product identity with store-specific offer data. This is the central reason for separating Catalog identity from Commerce's StoreProduct and StoreOffer.
- Legacy sale-unit semantics were inherited from Category and could fall back to a default when category data was absent. The target model instead gives each sellable ProductVariant an explicit SaleUnit.
- Legacy product deletion and historical references require deliberate protection; Catalog identity and published revision history must not be casually deleted or rewritten.

The former audit's Store ownership, Order history, cancellation, Cart, and payment findings are outside this Catalog evidence index and are not retained as Catalog requirements.

## 3. Evidence and approval rules

- Read-only legacy observations are not migration authorization.
- A mapping requires row-level evidence for identity, sale unit, package conversion, GTIN, Brand, media rights, and historical checkout semantics where applicable.
- Ambiguous rows remain unresolved; do not invent Product/Model/Variant relationships or infer conversion factors.
- Destructive migration requires an isolated target, verified backup/restore, deterministic mapping ledger, focused tests, and explicit approval at the migration gate.
- The migration plan and readiness report are historical design artifacts; current implementation status must be read from docs/status and current code.

## 4. Provenance

This index consolidates Catalog-specific material from the former root files:
- PRE_MIGRATION_CODE_AUDIT.md (only findings AUD-004 through AUD-006).
- LEGACY_DATA_AUDIT_RESULTS_2026-11-18.md.
- LEGACY_CATALOG_ROW_REVIEW_NOTES_v1.md.
- LEGACY_PRODUCT_TO_CATALOG_COMMERCE_MAPPING_SPEC_v1.md.
- CATALOG_PRODUCT_CATEGORY_CREATION_AND_BACKFILL_AUDIT_v1.md.
- CATALOG_COMMERCE_MIGRATION_READINESS_v1.md.

The mixed and non-Catalog portions of the former root audit are intentionally excluded. Git history retains the original files and their exact contents.
