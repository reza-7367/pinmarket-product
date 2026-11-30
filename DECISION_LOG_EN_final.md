# PinMarket — Decision Log (Full Reconciliation)

**Version:** 3.1 — Final (reconciled with code + full owner confirmation)
**Reconciled and confirmed on:** 2026-11-18 (Q&A session with the owner)
**Source of truth used:** code in `PinMarket-backup-pre-permission-audit-20261114` + `DECISION_LOG.md` v1.0 (2026-11-13) + `Technical-Baseline-*.txt` + `README.md` + `STAGE1_MIGRATION_CHANGESET.md`
**Supersedes:** `DECISION_LOG.md` v1.0 and v2.0 (nothing in v1.0 is deleted; changed statuses reference the old ID, per section 15 of v1.0)

---

## 0. How to read this document

### Important honesty notes

1. **Test results are the owner's report, not my run.** The owner stated (2026-11-18) that **all tests were run and passed.** I did not run them myself (Django and network access were unavailable); I only read the code. The exact count and run output were not provided; it is recommended to attach the output of `python manage.py test` to the repo. Passing tests do not contradict RISK-01, because the current test does not cover that case.
2. **Confirmation status:** every `DM-xxx` decision in this document was confirmed by the owner in the 2026-11-18 session and is `CONFIRMED`. No unconfirmed decisions remain. What is still open is only OPEN-005, 006, 007 (partly), 008 (partly), 009 (partly), 011, 012, and the risks / gaps in Part B.
3. Evidence is given as file paths so every line can be checked.

### Statuses

| Status | Meaning |
|---|---|
| CONFIRMED | Agreed by owner (from v1.0, the Technical Baseline, or the 2026-11-18 confirmation session) |
| IMPLEMENTED | Exists in code |
| INFERRED | Exists in code but the decision itself was never recorded; needs owner confirmation |
| PARTIAL | Some of the decision exists in code |
| NOT STARTED | No code found |
| OPEN | Still needs a design decision |
| DEFERRED | Intentionally postponed |
| DRIFT | Code and documents disagree |
| RISK | Known defect / hazard found in review that needs a work item |

### Test inventory (test functions found; **run result per owner report: all passed**)

| File | Test functions |
|---|---|
| `orders/tests.py` | 288 (also covers stores UI, accounts, cart, location, design-system checks) |
| `stores/tests.py` | 31 |
| `stores/test_admin_review.py` | 14 |
| `accounts/tests.py` | 2 |
| `cart/tests.py` | 0 (cart behaviour is tested indirectly from `orders/tests.py`) |
| **Total** | **≈ 335** |

---

# PART A — WHAT IS DONE

## A1. Project & technology (from v1.0, unchanged)

| ID | Decision | Status | Evidence |
|---|---|---|---|
| DM-001 | Project name PinMarket (formerly FreshMarket) | CONFIRMED | Package dir is still `FreshMarket/`; README title still "FreshMarket" (see DRIFT-07) |
| DM-002 | Target market Iran (Persian/RTL, Toman, Jalali dates) | CONFIRMED / IMPLEMENTED | `LANGUAGE_CODE='fa'`, `TIME_ZONE='Asia/Tehran'`, `common/jalali.py`, `templatetags/jalali.py` (`jdate`, `jdatetime`, `jdate_long`, `fa_digits`, `money`) |
| DM-003 | Python + Django | CONFIRMED / IMPLEMENTED | `requirements.txt` (Django 6.1.3) |
| DM-004 | Django Templates + Bootstrap + JS, no SPA | CONFIRMED / IMPLEMENTED | `templates/`, `static/` |
| DM-005 | PostgreSQL | CONFIRMED / IMPLEMENTED | `settings.DATABASES`, `psycopg 3` |
| DM-007 | Leaflet maps | CONFIRMED / IMPLEMENTED | `templates/common/_geo_js.html`, tile URL via `MAP_TILE_URL` env |
| DM-008 | Git + GitHub | CONFIRMED | `.gitignore` present (no `.git` in the zip) |
| DM-009 | Ubuntu + Nginx deployment direction | CONFIRMED | Config itself not done (see B6) |
| DM-010 | Modular monolith, no Redis/Celery/K8s | CONFIRMED / IMPLEMENTED | 5 apps: `common, accounts, stores, cart, orders` |
| DM-011 | Existing FreshMarket code is the starting point | CONFIRMED | Followed |
| DM-025 (updated) | **All tests have been run and passed** (v1.0 recorded only 3 tests) | CONFIRMED (owner report, 2026-11-18) | ≈ 335 test functions in the repo; run output not attached |

## A2. Identity & accounts

| ID | Decision | Status | Evidence / notes |
|---|---|---|---|
| DM-012 | One user can be both customer and seller | CONFIRMED / IMPLEMENTED | Any logged-in user can register a store (`stores/views.py::store_register`) |
| **DM-026** | **Custom User; login identifier is the mobile number in E.164 (`+989XXXXXXXXX`)**; `username` kept only as a read-only compatibility property | CONFIRMED / IMPLEMENTED | `accounts/models.py`, `managers.py`, `validators.py`. Login accepts `09…`, `+98…`, `0098…`, Persian/Arabic digits (`UserLoginForm.clean_username`, `UserManager.get_by_natural_key`). Supersedes FreshMarket's username login. **Confirmed by owner (2026-11-18): mobile-only login is final.** |
| **DM-027** | Email is optional and not unique; no email verification or password reset flow | CONFIRMED / IMPLEMENTED | `User.email blank=True`; `EMAIL_BACKEND` is console |
| **DM-028** | Passwords: ASCII printable only, 8–64 chars, plus Django's 4 validators | CONFIRMED / IMPLEMENTED | `common/textrules.py` (`password` kind), `settings.AUTH_PASSWORD_VALIDATORS` |
| **DM-029** | Address book: many `UserAddress` per user, one default, optional map point, optional 10-digit postal code | CONFIRMED / IMPLEMENTED | `accounts/models.py`, `accounts/views.py::profile_view`; checkout auto-defaults the first saved address |
| **DM-030** | Admin recovery command `make_superuser <mobile>` | CONFIRMED / IMPLEMENTED | `accounts/management/commands/make_superuser.py` (README also lists `set_username`, which does not exist: DRIFT-06) |

## A3. Input validation & UI conventions

| ID | Decision | Status | Evidence |
|---|---|---|---|
| **DM-031** | **Single rules table for text fields** (`RULES`): Persian-only for person/place names, Persian+digits for addresses/neighbourhood, mixed Persian/Latin for store/product names and descriptions, Latin-only slug. Enforced server-side by `RuleFormMixin` and client-side via `data-script` | CONFIRMED / IMPLEMENTED | `common/textrules.py`, `common/forms.py`. Normalises Arabic ي/ك to Persian ی/ک. **Confirmed by owner: keep the rule as is (no Latin letters for person names).** |
| **DM-032** | Money is always rendered with the `money` filter / `format_money` (Persian digits, thousands separator); no raw `{{ price }}` | CONFIRMED / IMPLEMENTED | README "قراردادهای ظاهری"; `UnifiedNumbersTests` |
| **DM-033** | Design system: one shared CSS (`static/css/freshmarket.css`), green primary `#15803D`, yellow accent only for discount/free delivery, Vazirmatn font and Bootstrap Icons served locally (no CDN); no emoji in UI except logo | CONFIRMED / IMPLEMENTED | `static/`, `DesignSystemTests`, `NoEmojiTests`. Font Awesome still loaded from CDN on not-yet-redesigned pages |

## A4. Stores, vendors, membership (v1.0 decisions + what was built)

| ID | Decision | Status | Evidence |
|---|---|---|---|
| DM-013 | User → Vendor is OneToOne | IMPLEMENTED / tests exist | `Vendor.user OneToOneField` |
| DM-014 | Vendor → many Stores; `Store.owner` removed | IMPLEMENTED / tests exist | migration `0008_remove_store_owner_vendor_store_vendor`; `Store.vendor` is `PROTECT` |
| DM-015/016/017 | `StoreMembership` with roles OWNER / MANAGER / STAFF; owner is also a membership | IMPLEMENTED / tests exist | `stores/models.py` |
| DM-018 | One membership per (store, user) | IMPLEMENTED | constraint `unique_store_membership` |
| DM-019 | At most one active OWNER per store | IMPLEMENTED | constraint `unique_store_owner` (conditional) |
| **DM-020 (v1.0: "implementation open")** | "Exactly one owner" | **now IMPLEMENTED** | `transfer_store_ownership` verifies exactly one active owner who equals `vendor.user`; `deactivate/update_role` refuse to touch the owner |
| DM-021/022/023 | Store creation through `create_store(...)`, atomic, with OWNER membership; no business logic in `save()` | IMPLEMENTED / tests exist | `stores/services.py` (now also validates map point in Iran, ≤4 categories, primary ∈ selected, 7 weekly-hours rows) |
| **DM-024 (v1.0: "in progress")** | Authorization = user + membership + role | **now IMPLEMENTED** | `stores/permissions.py` (`get_user_store_or_404`, `get_store_membership_or_404`). **An OWNER membership is valid only if `store.vendor.user_id == user.pk`.** One call site is wrong: see RISK-01 |
| **DM-034** | Role matrix: **OWNER** = everything incl. member management and ownership transfer; **MANAGER** = edit store, add/edit products, change order status, cancel orders; **STAFF** = view orders and move them forward only (cannot cancel, cannot edit products/store) | CONFIRMED / IMPLEMENTED | `stores/views.py`, `orders/views.py::_has_cancel_permission`, `MANAGER_ROLES`. **Confirmed by owner: STAFF stays as is.** |
| **DM-035** | Member management by OWNER only: add MANAGER/STAFF by registered mobile, change role, deactivate (history kept), reactivate with previous role; owner cannot be added as a member of own store | CONFIRMED / IMPLEMENTED | `stores/services.py`, `stores/views.py::store_member_*` |
| **DM-036** | Ownership transfer: to an active registered user; old owner's membership is deactivated (not demoted); new owner gets/creates a `Vendor`; all under row locks | CONFIRMED / IMPLEMENTED | `transfer_store_ownership`. **Confirmed by owner: the old owner's access is cut completely.** |
| **DM-037** | **Store approval by admin**: `Store.is_active` defaults to `False` ("approved by admin"); only approved stores are public, buyable and searchable. Owners/managers can still manage an unapproved store | CONFIRMED / IMPLEMENTED | `store_list`, `store_detail`, `get_user_store_or_404` docstring. `Vendor.is_active` exists but is **not used anywhere** (see RISK-09) |
| **DM-038** | **Two separate category concepts**: `StoreCategory` (صنف: what kind of store, max 4 + one primary, admin-managed) and `Category` (product category with a selling **unit**: عدد، کیلوگرم، لیتر… which applies to price/stock/quantity) | CONFIRMED / IMPLEMENTED | `MAX_STORE_CATEGORIES = 4`; `Category.unit` |
| **DM-039** | **Weekly opening hours**: 7 rows per store, each day CLOSED / OPEN_24H / REGULAR with up to 2 shifts; shifts may cross midnight; shifts may not overlap or touch. Legacy `opening_time/closing_time` fields kept for compatibility until migration completes | CONFIRMED / IMPLEMENTED | `StoreWeeklyHours`, `Store.is_within_hours`, `StoreHoursTests`, `TwoShiftTests`. Saturday = day 0 |
| **DM-040** | **Manual open/closed switch** (`is_open`) overrides hours: if off, the store takes no new orders even inside hours. Outside hours but switch on = customer may choose "ship at first opening" or remove the store from the order | CONFIRMED / IMPLEMENTED | `cart/cart.py::get_product_problem`, `orders/views.py::_build_groups`, `VendorOrder.deliver_at_opening` |
| **DM-041** | **Store edit approval workflow**: changes to name, address, phone, location, categories, delivery terms and logo go through `StoreEditRequest` and need admin approval (one PENDING request per store, DB-enforced; reject requires a reason). **Operational changes (`is_open`, weekly hours) apply immediately.** Pending logos live in private storage and are previewed only through an admin view | CONFIRMED / IMPLEMENTED / tests exist | `stores/services.py::submit_store_edit_request`, `stores/review_services.py`, `stores/storage.py`, `stores/admin.py`. **Confirmed by owner: intentional; weekly hours and the open/closed switch apply immediately.** |
| **DM-042** | Products belong directly to a **Store** (not to the Vendor); stock lives on the product row | CONFIRMED / IMPLEMENTED | `Product.store FK`. **This de-facto answers OPEN-001 and OPEN-002** — confirmed by owner; OPEN-001 and OPEN-002 closed |
| **DM-043** | Product validation: price 1 – 1,000,000,000 toman, stock ≤ 100,000, name/description via rules table, optional image. No product deletion (only deactivate) | CONFIRMED / IMPLEMENTED | `stores/forms.py::ProductForm`, no delete view found |

## A5. Location & discovery

| ID | Decision | Status | Evidence |
|---|---|---|---|
| DM-006 | **PostGIS** is the geographic database | CONFIRMED as the target; **currently interim Haversine in Python (DM-045)** | No `django.contrib.gis`, no geometry fields (see DRIFT-01) |
| **DM-044** | "Active delivery location" for a customer = saved address, a point picked on the map, or live GPS (session only, never saved); falls back to the user's default address with coordinates | CONFIRMED / IMPLEMENTED | `stores/location.py`, `stores/location_views.py` |
| **DM-045** | **Distance = straight-line Haversine in Python**; store list sorted: open first → inside delivery range → nearest → no-location last; radius filter 1/2/3/5/10 km; map API `/stores/api/nearby/` capped at 300 stores; Iran bounding box 24–40°N, 43–64°E | CONFIRMED / IMPLEMENTED | `common/geo.py`, `stores/location.py`. **Confirmed by owner: Haversine is interim; PostGIS later (DM-006 stays in force).** |
| **DM-046** | Map tiles from OpenStreetMap by default, replaceable via `MAP_TILE_URL` / `MAP_TILE_ATTRIBUTION`; `Referrer-Policy: strict-origin-when-cross-origin` so tiles are not blocked | CONFIRMED / IMPLEMENTED | `settings.py`; README warns OSM public tiles are not suitable for commercial traffic |
| **DM-047** | Search = case-insensitive `contains` on product name + description for active products of approved stores; store filter by store category | CONFIRMED / IMPLEMENTED | `stores/views.py::store_list`. No ranking, no pagination (see B4) |

## A6. Cart

| ID | Decision | Status | Evidence |
|---|---|---|---|
| **DM-048 (answers OPEN-003)** | **Multi-store cart.** A customer has one cart holding items from many stores. **The customer pays once, the whole amount together, even when buying from several stores** (owner-confirmed); the platform then settles with each vendor separately (DM-050). Session-based; for logged-in users it is mirrored to the DB and merged with the guest cart at login; only product id and quantity are stored and **price is always read live** | CONFIRMED / cart IMPLEMENTED; per-vendor settlement NOT STARTED (NF-03) | `cart/cart.py`, `cart/models.py`, `accounts/views.py` |
| **DM-049** | Per-add cap 999; an item with a problem (inactive product, inactive/closed store, not enough stock) is flagged and **blocks checkout** | CONFIRMED / IMPLEMENTED | `get_product_problem`, `cart_add` |

## A7. Orders

| ID | Decision | Status | Evidence |
|---|---|---|---|
| **DM-050 (answers OPEN-004)** | **The parent order is paid in one payment; each store ships its own goods separately with its own delivery fee; the platform settles with each vendor separately** (owner decision). Structure: one master `Order` (customer, recipient, address, map point) → one `VendorOrder` per store → `OrderItem`s; each store sees only its own `VendorOrder`; tracking code = `<orderId>/<NNN>` | CONFIRMED / structure and per-store delivery fee IMPLEMENTED / tests exist; **separate vendor accounting (settlement/commission) NOT STARTED** | `orders/models.py`; vendor settlement: NF-03 and OPEN-006 |
| **DM-051** | **Price snapshot**: `OrderItem.price` and `VendorOrder.delivery_fee` are frozen at order creation | CONFIRMED / IMPLEMENTED | `orders/views.py::order_create` |
| **DM-052** | **Stock is deducted at payment time. If even one item is sold out, the payment is not performed and stock is deducted from none of the items** (owner-confirmed). Implementation: all-or-nothing, atomic, fixed lock order Order → VendorOrder → Store → Product; idempotent if called twice. Accepted trade-off: the customer may only learn at the payment step that an item sold out. Implementation detail: on failure the whole order is cancelled (the customer must create a new order) | CONFIRMED / IMPLEMENTED / tests exist | `orders/services.py::finalize_payment` |
| **DM-053** | Per-store minimum order amount; per-store delivery decisions at checkout (out of range → must confirm removal; closed → wait or remove; far > 5 km → warning only) | CONFIRMED / IMPLEMENTED | `orders/views.py`, `stores/delivery.py` |
| **DM-054** | A new order automatically cancels the same customer's older **unpaid** orders | CONFIRMED / IMPLEMENTED | `order_create` (2nd transaction) |
| **DM-055** | **Status workflow is forward-only**: pending → processing → shipped → completed; **cancel is allowed from any non-final state and is final**; cancel returns stock if the order was paid; every change is logged with who/when | CONFIRMED / IMPLEMENTED / tests exist | `VendorOrder.ALLOWED_TRANSITIONS`, `change_status`, `VendorOrderStatusLog` |
| **DM-056** | **Cancel requires a reason** (preset list + optional text, or "other" with text); the reason is shown to the customer. Only OWNER/MANAGER may cancel | CONFIRMED / IMPLEMENTED | `CANCEL_REASONS`, `_cancel_reason_from_post` |
| **DM-057** | Vendors see only **paid** orders; customers see their own orders only (guessing another order id leaks nothing); admin order screens are read-only | CONFIRMED / IMPLEMENTED | `orders/views.py`, `orders/admin.py` |
| **DM-064** | Abandoned unpaid orders **do not expire** (until the same customer places a new order and DM-054 cancels them); accepted for now and to be revisited when a real gateway is connected | CONFIRMED / IMPLEMENTED | `orders/views.py::order_create`; related to NF-08 |

## A8. Delivery pricing (answers part of OPEN-007)

| ID | Decision | Status | Evidence |
|---|---|---|---|
| **DM-058** | Each store chooses **free** or **paid** delivery. Paid = `base + per_km × straight-line distance`, **rounded up to 500 toman**; optional free-delivery threshold; optional delivery radius (0.5–50 km); fee caps 1,000,000 toman | CONFIRMED / IMPLEMENTED / tests exist | `stores/delivery.py`, `StoreRegisterForm` |
| **DM-059** | New stores default to *paid*; "free" must be an explicit choice | CONFIRMED / IMPLEMENTED | `StoreRegisterForm.__init__` |

## A9. Payment (partial)

| ID | Decision | Status | Evidence |
|---|---|---|---|
| **DM-060** | **Payment is a simulator only** (`PAYMENT_SIMULATION`, default on only when `DEBUG`); real gateway must call `finalize_payment(order)` after server-side verification | CONFIRMED / PARTIAL | `orders/views.py::simulate_payment`, README "نکات تولید". v1.0 said payment must not start before the Order model is stable: the simulator pre-dates that decision |

## A10. Security & configuration (implemented)

| ID | Decision | Status | Evidence |
|---|---|---|---|
| **DM-061** | Secrets from environment: `DJANGO_SECRET_KEY` required (app refuses to start without it), `DJANGO_DEBUG` defaults to **off**, `DJANGO_ALLOWED_HOSTS` from env; when not DEBUG: secure cookies, HTTPS redirect, HSTS 1 year | CONFIRMED / IMPLEMENTED | `settings.py`, `.env.example` |
| **DM-062** | Open-redirect protection on every `next`/Referer redirect; all state-changing endpoints are POST + CSRF | CONFIRMED / IMPLEMENTED | `accounts/views.py::_safe_next`, `cart/views.py::_back`, `require_POST` |
| **DM-063** | Pending store logos are never publicly reachable (private storage, no URL) | CONFIRMED / IMPLEMENTED | `stores/storage.py` |

## A11. Geographic subsystem (PostGIS) — integrated from the Geo workstream

*Integrated into this repository on branch `integration/geo-postgis` (source: `reza-7367/pinmarket-geo`, commit `825bf59f`). The "IMPLEMENTED" status and evidence below were established by the Geo repository's own CI (PostgreSQL 18 + PostGIS 3.6) **before** integration. On the merged tree, GitHub Actions on PostGIS passed: the geo tests (64), the catalog/measurement tests (367), the full suite (779, 0 failures), the disposable privilege proof, and the pgsodium Ed25519 proof both alone and with PostGIS in the same cluster and database. Exact commits, limits and the remaining decisions are in `GEO_INTEGRATION_NOTES_v1.md`. Full original wording, open items (GEO-OPEN-01…05) and risks (GEO-RISK-01…03) remain in `GEO_DECISION_RECORD_v1.md`.*

| ID | Decision | Status | Evidence |
|---|---|---|---|
| **DM-078** | `Store.location` and `UserAddress.location` are stored **GeneratedField** columns of type `geography(Point,4326)`, derived from `longitude`/`latitude` (`ST_SetSRID(ST_MakePoint(lng, lat), 4326)::geography`; NULL if either input is NULL). `latitude`/`longitude` (Decimal 9,6) stay the **only source of truth** and are unchanged. Implements DM-006. | IMPLEMENTED | `common/spatial.py`, `stores.0015`, `accounts.0004`; `stores/test_location_field.py`, `accounts/test_address_location.py` |
| **DM-079** | A **GiST** index exists on `Store.location` (`stores_store_location_gist`). **No** index on `UserAddress.location` (no spatial queries on addresses; add by a separate migration if that changes). | IMPLEMENTED | planner uses the index (EXPLAIN test); address test asserts no index |
| **DM-080** | DB engine is `django.contrib.gis.db.backends.postgis`; `INSTALLED_APPS` adds `django.contrib.gis` and `django.contrib.postgres` (the latter is required by `GistIndex` in Django 6.1: check `postgres.E005`). | IMPLEMENTED | `FreshMarket/settings.py`; Spike run in CI |
| **DM-081** | The `postgis` extension is a **deployment prerequisite**, not created by a migration (it needs a superuser; conflicts with `POSTGRES_RUNTIME_PRIVILEGE_BOUNDARY_DESIGN_v1.md`). Hosts also need GDAL/GEOS/PROJ libraries. Test databases get the extension from Django's GIS test runner. | IMPLEMENTED (docs: `README_GEO.md`) | CI installs the libraries |
| **DM-082** | **Delivery fee and displayed distance stay Python Haversine** (`EARTH_RADIUS_KM = 6371.0088`); DM-045's fee rule is unchanged. PostGIS is used only to *select* stores. PostGIS `sphere` mode matches Haversine (within 5 m in tests); the default `spheroid` mode differs ~0.3 % and could shift 500-Toman-rounded fees, so it must not feed fees. | IMPLEMENTED | `common/test_postgis.py` |
| **DM-083** | Map API `nearby_json` is **two-stage**: PostGIS selects the nearest N (N = 300) with a padded `dwithin` prefilter when a radius is given (`r × 1.01 + 0.05 km`, because spheroid can measure up to ~0.3 % longer than Haversine); then `rank_stores` applies the existing sort (open first → in range → nearest → no-location last) and the **exact Haversine radius filter**. Behaviour is identical for ≤ 300 matching stores. **Amends DM-045 only for > 300 matches:** the 300 *nearest* are chosen first, instead of the first 300 after the open-first sort. | **CONFIRMED** (2026-11-22: the owner delegated this decision to the architect, who accepted it) / IMPLEMENTED | `stores/spatial.py`; parity tests in `stores/test_spatial_selectors.py` |
| **DM-084** | The Iran bounding box has **one source**: `common.geo.IRAN_BOUNDS` (helpers `in_iran`, `lat_in_iran`, `lng_in_iran`). Forms/services use the helpers; templates read the value injected by the `maps` context processor. | IMPLEMENTED | `common/test_geo.py`, `common/test_geo_templates.py` |
| **DM-085** | CI: GitHub Actions on `postgis/postgis:18-3.6` (PostgreSQL 18 is required by `catalog.0026`). Job **geo** (tests tagged `geo`) is required; job **full suite** is informational (`continue-on-error`) because 16 older tests in `stores.test_admin_review` and `orders.tests` already fail on the base commit (unrelated to geo; they appear to predate the `weekly_hours` change). Geo tests must carry `@tag('geo')`. **Full-suite part superseded by DM-093 (now required).** | IMPLEMENTED | `.github/workflows/tests.yml` |
| **DM-086** | `common/routing.py` defines the routing **contract only**: `RoutingProvider` protocol (`route(origin, destination) -> RouteResult`), `RouteResult`, `RoutingError` / `RoutingUnavailable`, and `StraightLineProvider` (= the Haversine used for fees). It is **not wired** into delivery or any view, adds no setting and no dependency. A road engine (OSRM / Valhalla / GraphHopper) would implement the protocol; using road distance for fees is a separate owner decision (DM-045 unchanged). | IMPLEMENTED (contract + tests only) | `common/test_routing.py` |
| **DM-087** | Map API input validation: `lat`/`lng` must be finite and within WGS84 range (|lat| ≤ 90, |lng| ≤ 180), and `south/west/north/east` must be complete, in range and ordered (`south ≤ north`, `west ≤ east`); otherwise HTTP 400. Points outside Iran but valid are still accepted (previous behaviour). **The bbox range rule is superseded by DM-089.** | IMPLEMENTED (partly superseded) | `stores/test_nearby_validation.py` |
| **DM-088** | `nearest_stores` without a radius orders by the **KNN operator** (`location <-> point`) so PostgreSQL walks the GiST index (`Limit → Index Scan … Order By`, no Sort). With a radius it keeps `dwithin` (index filter) + `ST_Distance` ordering. Found by the scale test: the first version did Seq Scan + Sort over all rows (57 ms at 30 k stores, linear growth). Measured after the change on 30 k synthetic stores in CI: 11 ms, 300/300 overlap with brute-force Haversine. Without a radius no tie-breaker on `id` is used (a second sort key would disable KNN); the final order is set by `rank_stores`. | IMPLEMENTED | `stores/test_spatial_performance.py` (plan assertions: index used, no Sort) |
| **DM-089** | Independent-review fixes. (a) **bbox is clamped, not rejected,** when it exceeds WGS84 range (Leaflet sends longitudes beyond ±180 on world copies; rejecting broke the map on some zoom levels); inverted (`south > north`, `west > east`), incomplete or non-numeric bbox is still 400. Supersedes the bbox-range part of DM-087. (b) `rank_stores` prefetches `weekly_hours` only on the path that sorts by `is_open_now` (with a location); with no location nothing is prefetched, so that path costs no more than on the base branch; `nearby_json` prefetches hours only for the ≤ 300 rows it returns. (c) KNN ordering gets an `id` tie-break (stable order for stores at identical coordinates); the plan test asserts the GiST index and the absence of a full `Sort`. (d) Wall-clock assertions removed from the scale tests (flaky on shared runners); plan assertions kept. | IMPLEMENTED | `stores/test_nearby_validation.py`, `stores/test_location_queries.py`, `stores/test_spatial_performance.py` |
| **DM-090** | The generated `location` column (stores.0015, accounts.0004) is `NULL` when latitude/longitude are incomplete or outside WGS84 (lat −90..90, lng −180..180, NaN included) instead of a PostGIS-wrapped wrong point. Decimal source columns are never changed and no row is deleted; `0,0` is a valid point in the database and is rejected on input only by the Iran bounds. Model `clean()` on `Store`/`UserAddress` rejects invalid pairs (admin path). Read-only pre-flight command `report_invalid_coordinates`. Migrations edited in place (nothing deployed; reverse-then-forward on a dev DB that applied the old version). **Confirmed by the owner (2026-11-23).** | IMPLEMENTED | `common/spatial.py`, `stores/test_location_coordinate_guard.py` |
| **DM-091** | PostGIS target series is **3.6.x** in all CI (Django jobs, privilege proof, pgsodium+PostGIS proof); every job prints PostgreSQL/PostGIS versions and fails outside 3.6.x. Verified: 3.6.4 + pgsodium 3.1.11 in one cluster and database passes the full Ed25519 proof. **Confirmed by the owner (2026-11-23); this part is closed.** The exact production pin remains an infrastructure decision. | IMPLEMENTED | `.github/workflows/*`, `devtools/postgres_privilege_proof/run.sh` |
| **DM-092** | Coordinate CHECK constraints on `stores_store` and `accounts_useraddress` (migrations `stores.0016`, `accounts.0005`, raw SQL, reversible): latitude and longitude are both NULL or both set; latitude ∈ [-90, 90]; longitude ∈ [-180, 180]; NaN rejected. Added **NOT VALID** and **not validated**: enforced for new INSERT/UPDATE rows, legacy rows are neither scanned nor changed. Consequence: any UPDATE on a legacy invalid row (even a rename) fails until its coordinates are fixed. `VALIDATE CONSTRAINT` is a later step, after audit (`report_invalid_coordinates`) and cleanup. The constraints are not part of the Django model state (Django has no NOT VALID), so `makemigrations --check` is unaffected. Owner-approved 2026-11-23. | IMPLEMENTED (VALIDATE: NOT DONE, by decision) | `stores/migrations/0016_*`, `accounts/migrations/0005_*`, `stores/test_location_coordinate_guard.py` |
| **DM-093** | CI policy: the **full suite is a required job** (`geo-tests` → `full suite (required, DM-093)`, no `continue-on-error`). Supersedes the "informational" part of DM-085. Product behaviour unchanged. Note: marking the job as a *required status check* for merging is a GitHub branch-protection setting, which is outside the repository and not changed here. | IMPLEMENTED (workflow) | `.github/workflows/geo-tests.yml` |
| **DM-094** | `devtools/ed25519_envelope_proof/postgres_product_create_proof.sql` change after the owner's restore `8ce8add` is approved as a **pure alias/qualification fix** (`cand.` qualifiers and `AS cand` in `lock_product_create_authority`). The version in `8ce8add` could not run to completion on PostgreSQL 18 because of an ambiguous column reference in PL/pgSQL; the corrected version (verified at `25ecbcd`) keeps the same assertions, grants and privilege semantics. Evidence: normalised diff is empty; keyword counts equal; the proof passes in the pgsodium job in both modes. | APPROVED | `devtools/ed25519_envelope_proof/postgres_product_create_proof.sql` |

Integration notes (no earlier decision is changed or deleted):

- **DM-006 / DM-045 / DRIFT-01:** DM-006 (PostGIS as the geographic database) is now implemented for store *selection* by DM-078…DM-083. DM-045 remains in force for the delivery fee and displayed distance (DM-082) and is amended only for the >300-match case by DM-083 (already CONFIRMED in the Geo record). DRIFT-01's "PostGIS timing is still undecided" is superseded by this section.
- **DM-081:** its reference to `POSTGRES_RUNTIME_PRIVILEGE_BOUNDARY_DESIGN_v1.md` is historical; that document is now superseded by `POSTGRES_PRIVILEGED_WRITE_BOUNDARY_DECISION_v2.md` (see the reconciliation notice at the end of the v1 document). The substance of DM-081 — the `postgis` extension is created by the migrator/DBA, never by a migration or by the Runtime/owner roles — is kept, and the CI/proof harness follows it. The disposable privilege proof passed with PostGIS objects in `public`, so the Runtime and verifier principals work unchanged for the boundary assertions it covers.
- **DM-085:** the "16 pre-existing failing tests" it mentions were all caused by tests still using the single-hours shape replaced by DM-039 (7 weekly rows); they were updated on this branch with no product change, and the full suite is green. DM-085's informational status of that job is unchanged until the owner decides (see the integration notes).
- **DM-081 / migrations:** `stores.0015` and `accounts.0004` rewrite their tables under ACCESS EXCLUSIVE (measured), and legacy out-of-range coordinates are silently wrapped by PostGIS, not rejected; a pre-flight check is proposed in the integration notes and the choice between pre-flight and a NULL-guarded expression is open.
- Geo-only IDs `GEO-OPEN-xx` / `GEO-RISK-xx` are a separate namespace and do not consume `RISK-nn` IDs.

---

## A12. F1 Signed Product Create — Installer decisions (owner-approved 2026-11-28)

| ID | Decision | Status |
|---|---|---|
| DM-095 | **F-A.** The pgsodium hardening is part of the Installer v5 contract: PUBLIC has no USAGE on schema `pgsodium` and no EXECUTE on any pgsodium function; the verifier alone holds USAGE on the schema and EXECUTE on `crypto_sign_verify_detached(bytea,bytea,bytea)`; Runtime has no direct pgsodium access; the ACL is checked exactly (dynamic scan) and any change, including after `ALTER EXTENSION pgsodium UPDATE`, is drift. **SUPERSEDES** the Stage 5 statement that the Installer "grants nothing on pgsodium" and relies on the extension's PUBLIC defaults. | Implemented + tested on PG16 synthetic; PG18/CI/real schema NOT yet run |
| DM-096 | **F-B.** `verify` tolerates, for exactly five CHECK constraints (four tables), exactly one reviewed alternative deparsing produced by `pg_restore` (AND associativity); no general normaliser; everything else is drift. | Implemented + tested on PG16 synthetic; PG18/CI NOT yet run |

| DM-097 | **O-7.1.** Least privilege for pgsodium: F1 supports only `crypto_sign_verify_detached(bytea,bytea,bytea)` for `pinmarket_verifier`; NO compensating or additional grants to `pgsodium_keyholder` / `pgsodium_keyiduser` / `pgsodium_keymaker`; pgsodium's other capabilities (key management, server keys, TCE) are explicitly outside the F1 support scope and unusable in an Installer-v5-managed database. Approved by the owner 2026-11-29. | Documented + tested on PG16 synthetic |
| DM-098 | **O-7.2.** Function identity for the verifier's pgsodium function is catalog-based (schema, name, argument types in order, return type, kind, language, SECURITY INVOKER, no function-level config, superuser owner, extension member); argument names are never part of identity; ACL verified independently; no fallback matching. | Implemented + tested on PG16 synthetic; PG18/CI NOT yet run |

Both F-A/F-B: manifests v1-v4 immutable; upgrade v4 -> v5 explicit, transactional, fail-closed, idempotent. Feature Flag OFF, D4 not executed. Details: `docs/design/F1_STAGE7_INSTALLER_V5_CONTRACT.md`.

# PART B — WHAT IS NOT DONE

## B1. Open questions from v1.0 — current state

| v1.0 ID | Topic | Real state now | Action |
|---|---|---|---|
| OPEN-001 | Product ownership | **Closed** — DM-042 (product → Store) confirmed | — |
| OPEN-002 | Inventory model | **Closed** — stock lives on the product and is deducted all-or-nothing at payment (DM-042, DM-052) | — |
| OPEN-003 | Multi-store cart | **Closed** — DM-048 | — |
| OPEN-004 | Order splitting | **Closed** — DM-050 (single payment; separate shipping and delivery fee per store; separate accounting with vendors) | Implement vendor settlement: NF-03 |
| OPEN-005 | Payment architecture | **Still OPEN** — only simulator exists (DM-060) | Decide: one payment for all stores vs per store; refunds; failure handling |
| OPEN-006 | Commission / revenue model | **Still OPEN** — nothing in code | Decide |
| OPEN-007 | Shipping model | **Partly resolved**: price rules done (DM-058); delivery *responsibility* (who delivers), timing/slots, courier model still open | Decide remainder |
| OPEN-008 | Location domain model | **Partly resolved** (DM-044/045); PostGIS, city/region entities not done | Decide PostGIS timing |
| OPEN-009 | Search & ranking | **Partly**: store ranking by open/range/distance exists; product search is plain `contains` | Decide |
| OPEN-010 | App boundaries | Unchanged: tests for several apps live in `orders/tests.py`; `common` holds text rules, geo, jalali | Consider splitting tests per app |
| OPEN-011 | Vendor verification | **Still OPEN**; `Vendor.is_active` exists but is unused (RISK-09) | Decide |
| OPEN-012 | Store lifecycle | **Still OPEN**; today only `is_active` (approved) + `is_open` (accepting orders) | Decide states (suspended/closed/…) |
| OPEN-013 | Reviews/ratings | DEFERRED, no code | — |
| OPEN-014 | API / DRF | DEFERRED, no code | — |
| OPEN-015 | Production deployment | DEFERRED, see B6 | — |

## B2. Functional gaps (no code found)

| # | Gap | Notes |
|---|---|---|
| NF-01 | **Real payment gateway** and payment status lifecycle | In production `simulate_payment` returns 404, so checkout dead-ends after the order is created |
| NF-02 | **Refunds / reversal** when money is taken but stock is gone, and when a paid order is cancelled | `change_status` returns stock but there is no money flow |
| NF-03 | **Separate settlement with each vendor, commission, vendor payouts** (now a confirmed requirement: DM-048 and DM-050) | No model/code exists for vendor share, commission or settlement; OPEN-006 is still open |
| NF-04 | **Customer-initiated cancellation** | Only vendors can cancel |
| NF-05 | **Notifications** (SMS/email) to customer and vendor on order events | `EMAIL_BACKEND` is console; no SMS integration |
| NF-06 | **Mobile-number verification (OTP)** | Anyone can register any number |
| NF-07 | **Password reset / account recovery for users** | Only the admin CLI command exists |
| NF-08 | **Expiry/cleanup of abandoned unpaid orders** | They stay `pending` until the same user places another order |
| NF-09 | **Product / store deletion or archive flow**, product multiple images, product reviews | Admin-only deletion today (and it cascades, see RISK-03) |
| NF-10 | **City / province / region entities** and city-based discovery (Technical Baseline §6) | Province/city are free text on addresses |
| NF-11 | **PostGIS** | DM-006 / DRIFT-01 |
| NF-12 | **Admin/moderation tooling** beyond Django admin: vendor approval, product moderation, suspension, audit trail | Phase 10 |
| NF-13 | **Reports / analytics for sellers** | Phase 9 |
| NF-14 | **Reviews and ratings** | Phase 11 |
| NF-15 | **API (DRF) and mobile clients** | Phase 13 |

## B3. Known defects & risks found in review (work items)

Severity: H = fix before launch, M = soon, L = cleanup. All items are `RISK` until fixed and tested.

| ID | Sev | Finding | Where | Suggested fix |
|---|---|---|---|---|
| RISK-01 | H | **Permission bug**: `order_detail` chains two `.filter()` calls over the multi-valued `store__memberships`; Django joins the table twice, so the role condition may be satisfied by *another user's* membership. A fake OWNER (active OWNER membership but not the vendor's real user) can pass if the store has any manager/staff. The existing test passes only because its store has a single member. *Derived from Django's documented semantics; not executed.* | `orders/views.py` ~379–393 | Use `get_store_membership_or_404` like the other views; add a regression test with an extra manager in the store |
| RISK-02 | H | `PAYMENT_SIMULATION` can be enabled with `DEBUG=0` through env (README says DEBUG-only) → free orders in production | `settings.py:35` | Raise `ImproperlyConfigured` if `not DEBUG and PAYMENT_SIMULATION` |
| RISK-03 | H | **Order history destroyed by cascades**: `OrderItem.product`, `VendorOrder.store`, `Order.user` are `CASCADE`; no snapshot of product/store name | `orders/models.py` | `PROTECT` or `SET_NULL`; add `product_name` / `store_name` snapshot fields |
| RISK-04 | H | Unverified mobile identity + no login throttling | `accounts/` | OTP verification; `django-axes` or equivalent |
| RISK-05 | H | Production config gaps: `SECURE_SSL_REDIRECT` without `SECURE_PROXY_SSL_HEADER` (redirect loop behind Nginx); media only served when `DEBUG`; no upload size/dimension limit; no `LOGGING`; no `CONN_MAX_AGE` | `settings.py`, `urls.py` | See B6 |
| RISK-06 | M | **N+1 queries**: `weekly_hours` never prefetched and `_weekly_schedule()` re-queries on every call (store list, map API, cart per item); `tracking_code` runs a `count()` per row; `finalize_payment` touches `item.product` without `select_related` | `stores/models.py:188`, `orders/models.py:125`, `orders/services.py:57` | `prefetch_related('weekly_hours')`, cache schedule on instance, store a `sequence` number on `VendorOrder` |
| RISK-07 | M | Cart DB mirror: `Cart.user` is a `ForeignKey` (not OneToOne), `.first() or create` can race, every change deletes and recreates all items; merging at login can mix carts if another user was already logged in | `cart/models.py`, `cart/cart.py`, `accounts/views.py` | `OneToOneField`, `get_or_create`, unique `(cart, product)`, redirect already-authenticated users away from login |
| RISK-08 | M | Money-captured-but-stock-gone must be reversed once a real gateway exists | `orders/services.py` | Design with NF-02 |
| RISK-09 | L | `Vendor.is_active` is dead (default False, never read) | `stores/models.py` | Enforce (OPEN-011) or remove |
| RISK-10 | L | `create_store` can raise `ValidationError` that `store_register` does not catch → 500 on a rare race | `stores/views.py` | Catch and attach to the form; also handle slug `IntegrityError` |
| RISK-11 | L | Lists have no pagination; store ranking loads all active stores into memory | `store_list`, `nearby_json` | Paginate; move to PostGIS (NF-11) |
| RISK-12 | L | Admin lists lack `list_select_related` (products, orders) | `stores/admin.py`, `orders/admin.py` | Add |
| RISK-13 | L | Code hygiene: duplicate imports in `stores/admin.py` and `accounts/urls.py`; helper `django_timezone_now` at bottom of `review_services.py`; English messages in admin review while the rest is Persian; mixed 2/4-space indentation in `stores/views.py`, `forms.py`, `models.py`; `.env.example` repeats DB variables and lacks `PAYMENT_SIMULATION` / `MAP_TILE_URL` | various | Run a formatter; clean imports |
| RISK-14 | L | Test layout: ~290 tests for many apps sit in `orders/tests.py`; `cart/tests.py` empty; no concurrency tests for `finalize_payment` / `change_status` despite the locking design | tests | Split per app; add concurrency tests |

## B4. Search, ranking, discovery (not done)

Product search relevance, ranking by distance/availability/popularity, category-aware search, pagination, filtering by delivery capability.

## B5. Phase status (replaces v1.0 section 11 "paused after Phase 0")

| Phase | v1.0 said | Reality |
|---|---|---|
| 0 Baseline | Completed | Completed |
| 1 Seller/Store foundation | NEXT | **Largely done** (membership, roles, transfer, edit approval). Remaining: RISK-01, Vendor verification, store lifecycle |
| 2 Product & inventory | Blocked | **Mostly done** (DM-042/043); no delete/archive, single image |
| 3 Location / PostGIS | Not started | **Partial** (Python Haversine, map, active location); no PostGIS |
| 4 Customer discovery | Not started | **Partial** (list, map, search, radius) |
| 5 Cart | Blocked | **Done** (needs RISK-07) |
| 6 Orders | Not started | **Done** except cancellation by customer, expiry, notifications |
| 7 Shipping | Not started | **Pricing done**; delivery responsibility/slots open |
| 8 Payment & commission | Not started | **Simulator only** |
| 9 Seller dashboard | Not started | **Partial** (products, orders, members, store edit); no reports |
| 10 Admin & moderation | Not started | **Partial** (store edit-request review, read-only orders); no vendor/product moderation |
| 11 Reviews | Not started | Not started |
| 12 Production | Not started | Not started (see B6) |
| 13 API / mobile | Later | Not started |

## B6. Production readiness checklist (Phase 12 — nothing done yet)

- [ ] Gunicorn + Nginx configuration, systemd unit
- [ ] HTTPS certificate; `SECURE_PROXY_SSL_HEADER` if TLS terminates at Nginx
- [ ] `collectstatic` and static serving (Nginx or whitenoise)
- [ ] Media serving through Nginx (`/media/` is only mapped when `DEBUG`)
- [ ] Upload limits (file size, image dimensions, `client_max_body_size`)
- [ ] Production PostgreSQL, backups, restore drill, `CONN_MAX_AGE`
- [ ] `LOGGING`, error reporting, monitoring
- [ ] Real payment gateway and a guard against the simulator (RISK-02)
- [ ] Real map tile provider with a key/contract (README warning)
- [ ] Environment/secret management; add `PAYMENT_SIMULATION`, `MAP_TILE_URL`, `MAP_TILE_ATTRIBUTION` to `.env.example`
- [ ] Login throttling, OTP (RISK-04)
- [ ] Run `python manage.py check --deploy`

---

# PART C — DRIFT BETWEEN DOCUMENTS AND CODE

| ID | Documents say | Code says | Resolution |
|---|---|---|---|
| DRIFT-01 | PostGIS is the geographic engine (DM-006, Technical Baseline) | Haversine in Python | **Resolved:** the owner confirmed Haversine is interim and PostGIS comes later; DM-006 stays in force and DM-045 is the interim solution. PostGIS timing is still undecided |
| DRIFT-02 | "3 tests pass" (DM-025) | ≈ 335 test functions | **Resolved:** DM-025 updated; all tests passed per owner report. Run output still not attached |
| DRIFT-03 | OPEN-001…004 are open and CRITICAL | Code already answers them | **Resolved:** all four closed (DM-042, 048, 050, 052) |
| DRIFT-04 | Payment must wait for a stable Order model | Simulator + `finalize_payment` exist | Record DM-060 as a deliberate stop-gap |
| DRIFT-05 | "Project is paused; Phase 1 is next" | Phases 1–3, 5–7, 9–10 largely or partly built | Replace section 11 with B5 |
| DRIFT-06 | README documents `set_username` | Command does not exist (only `make_superuser`) | Fix README |
| DRIFT-07 | Project name is PinMarket | Package `FreshMarket/`, README title and settings docstring still say FreshMarket; migration changeset is a historical Stage-1 note | Decide whether to rename the package; update README |
| DRIFT-08 | README: simulator works only when `DEBUG` is on | `PAYMENT_SIMULATION` is an independent env flag | Fix code (RISK-02) |
| DRIFT-09 | `STAGE1_MIGRATION_CHANGESET.md` lists a blocker (`accounts/validators.py` missing E.164 helpers) and says tests/migrations were not run | Helpers now exist in `validators.py` | Mark the changeset as historical; do not use it as current status |
| DRIFT-10 | v1.0 decisions never mention: edit-approval workflow, weekly hours, store categories, mobile login, role matrix, order status workflow, delivery pricing, session cart | All implemented | Added here as DM-026 … DM-063 |

---

# PART D — RECOMMENDED NEXT STEPS (in order)

1. ~~Run the test suite~~ — **done** (all passed per owner report). Remaining: attach the run output.
2. Fix **RISK-01** (permission bug) with a regression test, then **RISK-02**, **RISK-03** (cascades + snapshots, with migration).
3. ~~Owner confirms or corrects every `INFERRED` decision~~ — **done** (all confirmed).
4. Decide **OPEN-005 / 006** (payment architecture, commission and **how to settle separately with each vendor**, now a confirmed requirement) *before* integrating a gateway; then build NF-01/02/03/05.
5. Add identity hardening (**NF-06**, **RISK-04**).
6. Performance pass (**RISK-06**, **RISK-07**) and pagination.
7. Production checklist (B6).
8. Decide **PostGIS** (DRIFT-01) before store volume grows.
9. Vendor verification and store lifecycle (OPEN-011/012).

---

# PART E — DECISION CHANGE POLICY (unchanged from v1.0 §15)

1. Do not silently modify an old decision.
2. Mark the old decision `SUPERSEDED`.
3. Create a new decision ID.
4. Record the reason, affected models/code, migration and test implications.

*Next free decision ID: DM-099. Next free risk ID: RISK-15.*

*Note: DM-066…DM-077 are used in `ARCHITECTURE_RECONCILIATION_v3.2.md`, and DM-078…DM-094 in section A11. The earlier "DM-065" counter was stale.*


## 28. F1 Stage 8 — Pre-Staging readiness decisions (owner-approved 2026-11-30)

This section records the owner's approval of the B5 key-custody baseline and B8 stable-command caller contract. It does not claim implementation or Staging readiness. It supersedes the earlier proposal-only status of the corresponding Stage 6 runbooks.

| ID | Decision | Status | Evidence / guardrail |
|---|---|---|---|
| **DM-099 — Signing isolation and custody** | The private Ed25519 seed is accessed only by a dedicated signing process/component with its own non-human identity. Django Web Workers and the Runtime DB identity do not hold or read the seed. Phase 1 uses a platform Secret Manager through protected file/mount or in-memory retrieval; environment-variable injection is avoided. KMS/HSM-backed non-exportable signing is a later hardening evaluation. | **CONFIRMED — architecture only** | docs/runbooks/F1_STAGE6_B5_KEY_CUSTODY_SECURITY_REVIEW.md. Actual provider, process protocol, deployment identity and tests remain open. |
| **DM-100 — Key ceremony and audit** | Key ceremonies require two independent operators plus an observer. key_audit_log is append-only with no automatic deletion and restricted access. | **CONFIRMED — architecture only** | Operator names, archival/access policy and Staging rehearsal remain open. Key material must never enter logs/audit rows. |
| **DM-101 — Key rotation policy** | No fixed calendar rotation cadence is selected before command validity windows and operational rehearsal are known. Compromise revocation remains immediate and one-way. | **CONFIRMED — architecture only** | Validity window and rotation triggers remain open; do not invent a duration. |
| **DM-102 — Stable Product-create command identity** | The first real caller is the Django product-management form. It supplies a UUIDv4 command_id before the first attempt and persists/reuses it unchanged for every retry. Same ID + same semantic request replays; same ID + different request rejects; missing ID rejects while the signed-create flag is ON. Authorization is re-evaluated on replay; duplicate concurrent requests produce at most one effect. | **CONFIRMED — contract only** | No current production caller was found in the previous census. The actual view/form integration and real-schema E2E proof remain open. Future API/mobile callers reuse the same service contract; no HTTP endpoint/header is selected here. |

### Stage 8 status and safety boundary

Stage 8 is the working name for **Pre-Staging Architecture & Production Readiness Closure**; it is a readiness workstream, not a claim that Staging has begun. B5 and B8 policy selection is now closed at architecture level. B6 retention/capacity, B7 monitoring/alerting, B2/B10/B11 environment preflight, B9 restore/revocation rehearsal, and the final D4 gate remain to be closed with evidence.

Stage 7 Installer v5 remains **FUNCTIONALLY VERIFIED / ACCEPTANCE READY** on the evidence recorded in docs/runbooks/F1_STAGE7_FINAL_VERIFICATION_ADDENDUM.md; it is not a Staging/Production deployment. Feature Flag CATALOG_SIGNED_PRODUCT_CREATE_ENABLED remains OFF. D4 Runtime INSERT revocation has not been executed. No Staging/Production DB, credentials, roles/grants, keys, migrations or deployment were changed by these decisions.

*Next free decision ID: DM-103.*


## 29. F1 Stage 8 — B6 retention and capacity baseline (2026-11-30)

| ID | Decision | Status | Evidence / remaining work |
|---|---|---|---|
| **DM-103 — Phase-1 security-record retention** | Reaffirm D-F1-7: command ledger, nonce ledger and command outcomes remain online with no automatic cleanup/deletion; stable command identity and replay/conflict detection must hold across the complete history. Reaffirm B5-D4/DM-100: key_audit_log remains append-only with no automatic deletion. No TTL or arbitrary calendar retention period is introduced. | **CONFIRMED — policy baseline** | docs/runbooks/F1_STAGE6_B6_RETENTION_AND_CAPACITY_POLICY.md. Real-schema baseline, load measurements, growth forecast, platform capacity and backup/PITR evidence remain open. |
| **DM-104 — Archive/partitioning gate** | Archive and partitioning are not authorized in Phase 1. Any future proposal must preserve global command_id uniqueness, nonce non-reuse, replay outcome recovery, append-only audit integrity, and verified restore/rollback; it requires separate design and explicit owner approval. | **CONFIRMED — guardrail** | No archive/partition implementation is authorized. |

### B6 completion status

The retention policy baseline is now closed at architecture level. B6 is **not fully closed** until measured growth/capacity evidence, platform/DBA capacity confirmation, backup/PITR policy and B9 restore evidence are recorded. Backup retention is a separate operational policy and does not authorize deleting live security records.

*Next free decision ID: DM-105.*


## 30. F1 Stage 8 — B7 monitoring and alerting proposal (2026-11-30)

**DM-105 — Monitoring and alerting architecture proposal**  
**Status: PROPOSED — owner approval pending; not a confirmed decision.**

The proposed B7 model separates security, correctness, operational reliability, signing/key custody, capacity and clock-health signals. It preserves the B5 signing boundary and B6 append-only/no-cleanup policy. Monitoring must not grant Runtime access to protected ledgers or create a second write path.

The Stage 5 error taxonomy is mapped as follows: 42501 authorization/privilege denial; 22000 signature/key/window verification failure; 22023 invalid input; 23505 command digest conflict or nonce reuse (not ordinary exact replay); PM001 scope mismatch; 23503 missing Category; 25000 isolation-level violation; 40P01 deadlock. Thresholds, paging routes and SLOs must be derived from measured baselines and owner/platform approval, not guessed.

Detailed proposal: docs/runbooks/F1_STAGE8_B7_MONITORING_AND_ALERTING.md.

Open: owner approval of event taxonomy/severity model; monitoring/logging/paging provider; named operational owners; log retention/access policy; Secret Manager audit integration; measured thresholds; read-only observer design; alert delivery/noise tests; incident drills. B7 remains open until evidenced.

The proposal does not authorize code, SQL, migrations, grants, key operations, Staging/Production actions, D4 or Feature Flag enablement. Feature Flag remains OFF.

*Next free decision ID: DM-106.*


## 31. F1 Stage 8 — B2 / B10 / B11 platform preflight protocol (2026-11-30)

**DM-106 — B2/B10/B11 evidence protocol clarification**  
**Status: DOCUMENTED READINESS PROTOCOL; no provider, server version, or Staging configuration has been approved or verified.**

- B2: a tested read-only preflight script does not prove managed-provider compatibility. Written DBA/provider confirmation is required for pgsodium preload, `pgsodium.enable_event_trigger=off`, extension packaging/version, provider-supported server-key/getkey configuration, and PostGIS availability. Post-provisioning extension versions, Installer v5 verification and strict privilege census must be captured.
- B10: run the existing read-only clock checker on every application and dedicated signer host against the target Staging DB. Require median skew <1 second and separately verify positive NTP/provider synchronization; the script's exit status checks skew, not NTP state.
- B11: record the exact PostgreSQL and extension version tuple. Current CI baseline is PG18, pgsodium 3.1.11 and PostGIS 3.6.x. If Staging uses another PostgreSQL major, same-major real-schema validation is required; minimum-version acceptance alone is not enough.

Protocol: `docs/runbooks/F1_STAGE8_B2_B10_B11_PLATFORM_PREFLIGHT.md`.

B2/B10/B11 remain OPEN / NOT PROVEN ON REAL STAGING. This protocol does not authorize provisioning, restart, key ceremony, D4, Staging deployment or Feature Flag enablement. The flag remains OFF.

*Next free decision ID: DM-107.*


## 32. F1 Stage 8 — B9 restore-time revocation reconciliation finding (2026-11-30)

**DM-107 — Post-marker key revocation recovery gap**  
**Status: OPEN SECURITY FINDING — no recovery mechanism is approved by this entry.**

A database restore to a marker older than a key revocation can restore the public-key registry and `key_audit_log` to their earlier state. A formerly revoked key may therefore appear ACTIVE in the restored database. Removing its private seed from Secret Manager prevents new signatures but does not, by itself, prove that previously signed, unconsumed commands are rejected.

Required owner decision: define an independent durable source of truth for revocation events and a fail-closed reconciliation procedure that runs before the restored application or signed-command path can serve requests. The contract must cover key identifiers, ordering/idempotency, evidence integrity, access control, auditability, failure behavior and proof that no post-marker revocation is lost. Do not assume that a backup, a secret deletion or the restored database's own audit rows solve this problem.

B9 remains OPEN until the owner approves the mechanism and an isolated restore test demonstrates that a key revoked after the backup marker remains rejected, including for a command signed before revocation but not yet consumed. No implementation or operational change is authorized by this finding.

Protocol: `docs/runbooks/F1_STAGE8_B9_RESTORE_REVOCATION_REHEARSAL.md`.

*Next free decision ID: DM-108.*


## 33. F1 Stage 8 — B9 independent revocation authority (2026-11-30)

**DM-108 — Option A architecture approval**  
**Status: APPROVED BY OWNER — architecture baseline only; implementation and operational proof remain OPEN.**

The owner approved Option A: an independent append-only revocation journal, authority-signed canonical snapshots and an external recovery gate. The approval covers the provider-neutral architecture and mandatory safety properties, not a specific provider or implementation.

Binding requirements:
- Revocation is event-first: durably commit the immutable authority event before applying the local one-way REVOKED transition.
- Before the authority event becomes effective, signed-command ingress must be quiesced and all in-flight signed-command transactions drained or conclusively fenced. The gate covers every path to the database function, not only Django.
- If the authority event commits but local transition/verification fails, keep signed-command ingress closed and reconcile idempotently; never erase or roll back the authority event.
- The authority journal/head is outside the product database restore domain. Snapshots are canonical, signed by a key distinct from Product command-signing keys, and freshness is verified against the latest independently discovered authority head.
- Restore reconciliation applies every post-marker revocation and proves rejection of pre-signed, unconsumed commands before traffic resumes.
- Recovery readiness is external, fail-closed and bound to the exact target, restore generation/marker, candidate release and authority head. A DB-only readiness flag is insufficient.
- Runtime and Product signer receive no authority journal, authority signing-key, recovery-gate administration or revocation-event write privileges.

Binding contract: `docs/design/F1_STAGE8_B9_INDEPENDENT_REVOCATION_AUTHORITY_CONTRACT.md`. Option comparison: `docs/design/F1_STAGE8_B9_INDEPENDENT_REVOCATION_AUTHORITY_PROPOSAL.md`.

Deferred decisions (not included in this approval): provider, API/transport, concrete serialization/hash/signature algorithms, trust bootstrap and authority-key ceremony, operator identities, recovery coordinator/gate enforcement implementation, replication/durability policy and operational SLOs. Resolve these before implementation/provider commitment.

DM-107 remains the underlying security finding. **B9 remains OPEN** until implementation and isolated restore/concurrency rehearsal pass. This approval does not authorize code, SQL, migration, role/grant, key operation, provider provisioning, Staging/Production deployment or restore, D4, or Feature Flag enablement. Feature Flag remains OFF.

*Next free decision ID: DM-111.*

## 34. F1 Stage 8 — B9 trust bootstrap and authority signing-key custody (2026-11-30)

**DM-109 — Trust hierarchy and bootstrap architecture**  
**Status: APPROVED BY OWNER — architecture baseline only; implementation remains unauthorized.**

Following DM-108 approval of the independent revocation authority architecture, a provider-neutral trust-bootstrap proposal has been drafted. It separates (1) an offline root trust anchor that authenticates versioned trust manifests, (2) a dedicated online authority snapshot-signing key, and (3) monotonic trust epoch/head state held by the external recovery gate outside the Product DB restore domain.

Binding safeguards include independent out-of-band root-fingerprint verification at bootstrap; strict authority/key-purpose/algorithm binding; monotonic trust epochs and manifest sequences; anti-rollback verification against externally held state; controlled online-key rotation; fail-closed suspension and root-authorized re-anchoring after online-key compromise; and a separate emergency recovery trust process for root-key loss/compromise. Root, journal-writer, snapshot-signer and recovery-gate duties remain separated. Private key material is never stored in Git, Product DB, CI, Runtime or Product signer.

Detailed proposal: `docs/design/F1_STAGE8_B9_TRUST_BOOTSTRAP_AND_AUTHORITY_KEY_CUSTODY_PROPOSAL.md`.

No provider, Secret Manager/KMS/HSM, cryptographic algorithm, quorum model, named custodian, recovery-anchor count, transport or implementation is selected. No key or secret was generated or provisioned. DM-109 approves the trust hierarchy and security invariants only. Concrete algorithms, provider, root quorum/recovery-anchor model, named custodians, transport and implementation remain deferred. No key or secret was generated or provisioned. B9 remains OPEN; Feature Flag remains OFF.

*Next free decision ID: DM-110.*


## 35. F1 Stage 8 — B9 journal integrity and freshness assurance (2026-11-30)

**DM-110 — Tamper-evident journal chain and independently anchored head**  
**Status: APPROVED BY OWNER — architecture baseline only; implementation remains unauthorized.**

The owner approved a provider-neutral architecture to protect the independent revocation journal against event alteration, reordering, suffix truncation, forked histories and replay of stale but validly signed checkpoints. It proposes canonical sequenced events with predecessor digests, signed head checkpoints and an independently maintained monotonic checkpoint registry outside both the Product DB restore domain and journal-writer administrative domain.

For revocation completion, the proposal requires a durable journal append plus a durable independent checkpoint receipt before declaring the revocation effective and applying the local REVOKED projection. Failure keeps signed-command ingress quiesced until idempotent reconciliation. Restore must verify the complete chain through the registry's latest head; signature validity or timestamps alone are not freshness.

Proposal and binding approved contract: `docs/design/F1_STAGE8_B9_JOURNAL_INTEGRITY_AND_FRESHNESS_PROPOSAL.md`; `docs/design/F1_STAGE8_B9_JOURNAL_INTEGRITY_AND_FRESHNESS_CONTRACT.md`.

No hash/signature algorithm, canonical serialization, provider, separate-witness topology, registry replication model, API or implementation is selected. DM-110 approves the integrity/freshness invariants and revocation completion ordering only. Registry topology, algorithms, serialization, provider and implementation remain deferred. No implementation is authorized. B9 remains OPEN; Feature Flag remains OFF.

*Next free decision ID: DM-111.*

## 36. F1 Stage 8 — DM-111 approved contract: disaster recovery of the independent authority registry (2026-11-30)

**Status: APPROVED BY OWNER — binding architecture baseline.**

DM-111 addresses the remaining circularity in recovering the monotonic checkpoint registry itself. A registry cannot establish its own latest state by consulting only its journal or its own backup. The proposal requires independent append-only continuity evidence for each accepted registry advancement, independently controlled witnesses/evidence repositories, monotonic receipt verification, quarantined restore, and fail-closed behavior whenever a unique latest head cannot be proven.

A registry backup is only a candidate until reconciled against independent continuity evidence. Total loss or disagreement of that evidence must not permit rollback to an old backup or self-bootstrap from the journal. A separately governed emergency re-genesis may be considered only as a new authority generation with new key identities and invalidation of all prior-generation keys/commands; it is not a continuity-preserving shortcut.

Proposal: `docs/design/F1_STAGE8_B9_REGISTRY_DISASTER_RECOVERY_PROPOSAL.md`.

**Open for owner decision:** whether to approve these invariants; witness independence/quorum model; receipt/acknowledgement protocol; emergency re-genesis policy. No implementation/provider/topology is selected or authorized. B9 remains OPEN; Feature Flag remains OFF.

*Next free decision ID: DM-112.*


## 37. F1 Stage 8 — DM-112 registry/witness topology assessment (2026-11-30)

**Status: NON-BINDING TECHNICAL ASSESSMENT — no owner decision recorded. DM-111 remains a proposal.**

Compared three topology choices for the monotonic checkpoint registry and independent continuity evidence: (A) protected registry component within the external Recovery Gate, (B) standalone independent Witness, and (C) hybrid registry/enforcement point plus separately administered witness evidence.

The technical recommendation is to investigate Option C (hybrid) first because it separates readiness enforcement from the independent evidence needed to recover the registry. Option B remains a credible alternative. Option A is acceptable only if its administrative, storage, backup and recovery boundaries are genuinely isolated and independent witness evidence is retained.

A candidate PREPARED → registry compare-and-set → witness COMMITTED → final acknowledgement protocol is documented to address non-atomic cross-system writes. It is not claimed to be atomic or implementation-ready; crash-point, retry, concurrency and recovery tests are mandatory.

Assessment: `docs/design/F1_STAGE8_B9_REGISTRY_AND_WITNESS_TOPOLOGY_ASSESSMENT.md`.

**DM-111 and DM-112 are APPROVED.** DM-112 selects Option C; DM-113 subsequently resolves Phase 1 witness acceptance as two independently administered Witnesses with both required (2-of-2). Provider, algorithms and operational targets remain implementation gates. No implementation or operational action is authorized. B9 remains OPEN; Feature Flag remains OFF.

## 38. F1 Stage 8 — DM-111 registry disaster recovery and DM-112 hybrid topology (2026-11-30)

**Owner approval recorded:** The owner accepted the recommended architecture.

### DM-111 — APPROVED
The owner approved the registry-disaster-recovery invariants: independent append-only continuity receipts outside the registry's own failure domains; independently controlled witnesses/evidence repositories; monotonic latest-head proof; quarantined restore; no self-bootstrap from the journal or registry backup under examination; and fail-closed behavior whenever a unique latest state cannot be proven.

Total loss of continuity evidence cannot justify rollback to an old backup. Any emergency re-genesis requires a new authority generation, new key identities, invalidation of all prior-generation signing keys/commands and a separately approved emergency procedure. This is not a continuity-preserving shortcut.

Binding contract: `docs/design/F1_STAGE8_B9_REGISTRY_DISASTER_RECOVERY_PROPOSAL.md` (approved contract; filename retained for history).

### DM-112 — OPTION C APPROVED AS DETAILED-DESIGN DIRECTION
The owner approved the recommended hybrid direction: the Recovery Gate remains the readiness enforcement point / registry front, while independently administered witness/evidence domains retain continuity receipts and attest registry advancement.

The candidate PREPARED → registry compare-and-set → witness COMMITTED → final acknowledgement protocol is accepted as a design direction to refine and test, not as a proven atomic transaction.

**Explicitly deferred:** witness count and quorum, provider/cloud account, storage and geographic topology, precise commit/receipt atomicity protocol, cryptographic algorithms/serialization, RTO/RPO, SLOs, named operators and emergency re-genesis quorum/anchors. These require further design and evidence.

**Authorization boundary:** DM-111 and DM-112 approve architecture only. No implementation, provider selection, key ceremony, infrastructure provisioning, SQL/schema/migration, roles/grants, deployment, restore, D4 or Feature Flag action is authorized. B9 remains OPEN; keep `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.

## 39. F1 Stage 8 — DM-113 Registry/Witness commit and reconciliation protocol (historical proposal; superseded by Decision 40)

**Historical status: PROPOSAL ONLY — superseded by owner-approved Decision 40.**

DM-113 refines the approved DM-112 Option C direction without changing DM-108/109/110 or the approved DM-111 invariants. It proposes a stable `advancement_id` and immutable request, followed by durable Witness PREPARED → Registry compare-and-set commit receipt → Witness COMMITTED receipt. Final success is permitted only after all three records are independently verified.

A single unresolved advancement per authority generation is recommended to prevent overtaking. Retries reuse the same advancement_id; same ID with changed semantics is rejected. Unknown Registry outcome, unavailable Witness, missing receipt or contradictory heads never imply abort or success. Recovery must reconcile the exact original operation; uncertainty keeps the gate closed.

The proposal includes crash-point behavior, reconciliation, DM-108/110 revocation integration and mandatory acceptance tests. DM-113 approval later resolved the architecture-level witness count/quorum, linearizability requirement and permanent-loss behavior. Receipt schema/cryptographic suite implementation, provider, infrastructure, RTO/RPO/SLOs and named operators remain implementation/operational gates.

Document: `docs/design/F1_STAGE8_B9_REGISTRY_WITNESS_COMMIT_RECONCILIATION_PROTOCOL.md`.

**No implementation or operational action is authorized.** B9 remains OPEN; `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.



## 40. F1 Stage 8 — DM-113 approved Registry/Witness protocol (2026-11-30)

**OWNER APPROVAL RECORDED — DM-113 APPROVED; architecture-level decisions CLOSED.** The owner explicitly delegated approval and closure of the DM-113 design decisions to the architecture lead.

Binding Phase 1 rules:
- Stable immutable `advancement_id`; same ID/same semantics is idempotent, same ID/different semantics fails closed.
- **Two independently administered Witness domains; 2-of-2 required.** Both durable PREPARED receipts precede Registry CAS; both durable COMMITTED receipts follow independent verification of the exact Registry receipt. No 1-of-2 fallback, majority/degraded mode or silent witness substitution.
- Registry CAS must be linearizable per authority generation and backed by durable authenticated read-after-write verification.
- Registry and each Witness must provide authenticated durable lookup by advancement_id. Requests/receipts use versioned deterministic canonical serialization and domain-separated cryptographic binding; concrete suite/library is subject to implementation security review, with no bespoke crypto.
- Unknown outcome, unavailable Witness, missing receipt, permanent evidence loss or conflicting heads remain unresolved/fail-closed. No timeout-based abort, synthetic receipt, backdating, or success based on Registry alone.
- Dedicated non-human reconciliation coordinator is restricted to submit/retry/read/verify; it cannot administer trust, storage, journal, signing keys or Recovery Gate policy. Registry and Witness administrators/credentials remain separate.
- Permanent Witness loss requires restoration of that exact witness history from independently verified evidence. If impossible, the affected authority generation remains disabled; any new generation/re-genesis requires DM-109/DM-111 controls and separate approval.

The binding contract is `docs/design/F1_STAGE8_B9_REGISTRY_WITNESS_COMMIT_RECONCILIATION_PROTOCOL.md`. This supersedes DM-113's earlier non-binding/pending status. Provider, infrastructure, concrete crypto suite, operational SLO/RTO/RPO, named operators and isolated acceptance evidence remain implementation/operational gates, not unresolved architecture choices.

**Authorization boundary:** DM-113 approves architecture only. No implementation, provider selection, key/secret operation, provisioning, schema/SQL/migration, role/grant, deployment, restore, D4 or Feature Flag action is authorized. B9 remains OPEN pending implementation and isolated proof; `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.

## 41. F1 Stage 8 — DM-114 Root Trust Governance and Emergency Re-anchoring (2026-11-30)

**APPROVED BY OWNER VIA EXPLICIT DELEGATION — architecture decisions closed.**

Binding decisions:
- Root custody requires **2-of-3 independent Root custodians** plus an independent observer; no one person can use/recover the Root.
- A separate Emergency Recovery Authority (ERA) requires **2-of-3 independent recovery trustees** plus an independent observer. Root custodians and ERA trustees must not overlap.
- ERA is independent of Root, Product/authority runtime, journal, Registry, Witness, Product DB, CI and Recovery Gate runtime. It can authorize only a narrowly scoped Root re-anchor, not routine manifests, snapshots, revocations or Product commands.
- ERA verification material is pinned during initial bootstrap and independently fingerprint-verified through two controlled channels. If ERA trust is lost, no self-replacement is permitted; the authority generation remains disabled unless a separately approved DM-111 re-genesis path is invoked.
- Emergency re-anchoring closes the gate, preserves evidence, obtains 2-of-3 ERA authorization, creates a new Root ID under 2-of-3 custody, verifies its fingerprint out-of-band, atomically updates verifier trust state, issues monotonic trust manifest, rebuilds/verifies authority state through DM-110/111/113, and requires isolated acceptance before separately authorized reopening.
- Public trust manifests may travel over multiple channels, but authenticity comes from pinned trust and signatures. Verifier trust-store update must be atomic; partial bundles, rollback and stale state fail closed.

Binding contract: `docs/design/F1_STAGE8_B9_ROOT_TRUST_GOVERNANCE_AND_EMERGENCY_REANCHORING_CONTRACT.md`. DM-109 is refined, not weakened. Provider, concrete crypto/threshold technology, hardware, named people/sites, operational targets and acceptance evidence remain implementation gates.

No key/secret, provider, infrastructure, code, schema, SQL, migration, role/grant, deployment, restore, D4 or Feature Flag action is authorized. B9 remains OPEN; `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.

## 42. F1 Stage 8 — DM-115 Witness independence and common-mode failure controls (2026-11-30)

**APPROVED BY OWNER VIA EXPLICIT DELEGATION — architecture decisions closed.**

The two DM-113 Witnesses must be independent across administrative ownership, identity/privileged access, infrastructure control plane, storage, backup/restore, cryptographic identity, audit and physical/region disaster domain. The Registry/Recovery Gate is a third independently administered and recovered domain. Separate accounts or regions under one provider-wide super-admin do not qualify. No shared privileged human/credential may administer both Witnesses. A common-mode dependency register is mandatory; no common dependency may allow one actor/control plane to alter both histories. Outages may block acknowledgement but never permit 1-of-2 success.

Compromise or unverified loss of either Witness closes the gate. Exact history must be restored from independently verified evidence; otherwise the authority generation remains disabled. No silent substitution or synthetic receipt.

Binding contract: `docs/design/F1_STAGE8_B9_WITNESS_INDEPENDENCE_AND_COMMON_MODE_FAILURE_CONTRACT.md`. Provider, accounts, regions, named operators, network/storage products and SLO/RTO/RPO remain infrastructure qualification gates.

No provider/infrastructure provisioning, credentials, keys/secrets, code, schema, SQL, migration, role/grant, deployment, restore, D4 or Feature Flag action is authorized. B9 remains OPEN; `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.

*Next free decision ID: DM-116.*


## 43. F1 Stage 8 — DM-116 approved Final B9 Execution Readiness and Acceptance Package (2026-11-30)

**APPROVED BY OWNER VIA EXPLICIT DELEGATION — architecture/acceptance documentation baseline closed.** DM-116 consolidates approved DM-108…DM-115 into a traceable readiness package with separate readiness dimensions, mandatory dependency order, 20 acceptance test families, evidence provenance, severity policy and all-or-nothing B9 exit criteria.

Binding package: `docs/design/F1_STAGE8_B9_FINAL_EXECUTION_READINESS_AND_ACCEPTANCE_PACKAGE.md`.

DM-116 confirms that architecture approval is not implementation, infrastructure qualification, security acceptance, recovery rehearsal or rollout approval. Provider, concrete cryptographic implementation, quantitative SLO/RTO/RPO/capacity thresholds, named operators and all operational activities remain gated. Critical/High findings block acceptance; no exception may weaken DM-108…115 invariants. B9 remains OPEN until every exit criterion is evidenced and separately reviewed.

**Authorization boundary:** no code, SQL/schema/migration, role/grant, key/secret, provider, infrastructure, Staging/Production, restore, D4, deployment or Feature Flag action is authorized. `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`.
