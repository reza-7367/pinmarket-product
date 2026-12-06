# PinMarket Product Catalog — Project Overview

**Repository:** reza-7367/pinmarket-product  
**Authoritative continuation branch:** feature/f1-provisioning-installer  
**Product area:** PinMarket Product Catalog and its directly required Commerce, Measurement, governance, and F1 provisioning/security contracts.

## Purpose

Build a reliable, governed, reusable product catalog for PinMarket: a canonical source of product identity, taxonomy, attributes, variants, packages, brand/GTIN identity, revision history, and publication rules. The Catalog must remain distinct from commercial offers and physical inventory.

The wider PinMarket product is a modular marketplace platform. This repository contains shared product foundations and related implementation work; it is not a reason to duplicate or independently redesign protected Stores, Cart, Orders, or Logistics domains.

## Scope

- **Catalog:** canonical Product, optional ProductModel, sellable ProductVariant, categories, attributes, brands, GTIN, VariantPackage, canonical SaleUnit, revision and publication governance.
- **Commerce:** StoreProduct, StoreOffer, CommercialPackage, prices, availability, and market-specific commercial terms for Retail B2C and Wholesale B2B.
- **Measurement:** shared dimensions, MeasurementUnit definitions, revisions, and dimension-safe conversion.
- **F1 provisioning/security:** signed Product Create foundations, PostgreSQL protected-write boundaries, installer contracts, trust, verification, and operational readiness gates.
- **Inventory:** approved as an independent bounded context and Django app, but detailed design, migration, and implementation are deferred until the separate gate is authorized.

## Current reality

The repository contains substantial Catalog and F1 implementation, but the overall product is not release-complete. C8.1 remains OPEN / BLOCKING — NO-GO; C8.2 remains blocked. F1 Stage 8 B9 Phase B and other operational acceptance evidence also remain open. See PROJECT_STATE.md and OPEN_DECISIONS.md before any implementation.

## Start here

1. Read the root CHATGPT_WORKING_AGREEMENT.md.
2. Read all core documents listed in DOCUMENT_INDEX.md.
3. Verify the live GitHub branch and HEAD.
4. Read the specialist contracts and evidence relevant to the requested work.
5. Continue only from the latest evidence-backed, authorized stage.

## Related entry points

- [Product roadmap](PRODUCT_ROADMAP.md)
- [Current project state](PROJECT_STATE.md)
- [Project architecture](PROJECT_ARCHITECTURE.md)
- [Approved decision index](PRODUCT_DECISIONS.md)
- [Open decisions and gates](OPEN_DECISIONS.md)
- [Development guidelines](DEVELOPMENT_GUIDELINES.md)
- [Repository setup and developer instructions](../README.md)
- [Full document map](DOCUMENT_INDEX.md)
