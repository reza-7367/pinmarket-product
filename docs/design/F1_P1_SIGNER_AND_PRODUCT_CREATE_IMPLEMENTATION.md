# F1-P1 — Isolated Signer and Catalog Product-create Entry

**Date:** 2026-11-30  
**Repository/branch:** `reza-7367/pinmarket-product` / `feature/f1-provisioning-installer`  
**Scope:** Code implementation only. No live key, provider, host, database role, grant, migration, D4 or Feature Flag operation.

## 1. Implementation summary

F1-P1 has two coordinated code tracks:

- **B5 signer boundary:** the Django application no longer loads the Ed25519 private seed from settings or process environment. It sends a canonical Product-create envelope to a standalone local signer process over an AF_UNIX socket.
- **B8 caller boundary:** a distinct Catalog Product-identity form creates and retains a caller-owned UUIDv4 command ID in server-side DB-backed Django session state. The form is separate from `stores.Product`, which remains the store's sellable/inventory item.

## 2. B5 — signer process and custody boundary

### Code added/changed

- `catalog/security/signing.py`
  - Loads only a raw 32-byte seed from a regular, signer-owned file.
  - Opens with `O_NOFOLLOW`; rejects symlinks, non-regular files, wrong owner, group/other permissions, non-exact seed length and additional hard links.
  - Keeps private seed out of repr output.
- `catalog/security/signer_daemon.py`
  - Standalone module; does not import Django settings or ORM.
  - Requires a different OS UID for signer and web worker.
  - Uses Linux `SO_PEERCRED` to authenticate the caller UID.
  - Accepts only the signer's own key ID and the v1 USER / PRODUCT_CREATE / CATEGORY envelope with the expected payload shape.
  - Uses a local Unix socket only, caps frames at 4 KiB and concurrent signing requests at 16, and returns generic rejection responses without request data.
- `catalog/security/signer_client.py`
  - Web-side IPC client; no in-process fallback.
  - Fails closed if socket is missing, unavailable, timed out or rejects the request.
- `catalog/services/signed_product_create.py`
  - Builds and encodes the envelope, then requests the detached signature from the isolated signer.
- `FreshMarket/settings.py`
  - Removes `CATALOG_SIGNING_PRIVATE_KEY_HEX`.
  - Retains only non-secret key ID and socket-path configuration.
- `ops/signer/pinmarket-catalog-signer.service.example`
  - Example systemd unit showing a dedicated non-human UID, read-only secret mount, local socket, no core dumps and no database credentials.

### Not done / operational gates

No seed has been generated, copied, mounted, provisioned or used. No service has been installed or started on a real host. The systemd file is an example, not a deployment. Provider selection, Secret Manager setup, signer UID/GID assignment, key ceremony, backup/recovery and Staging rehearsal remain open. CI uses only a synthetic test key.

## 3. B8 — caller-owned command identity and form

### Code added/changed

- `catalog/forms.py`, `catalog/views.py`, `catalog/urls.py`
- `catalog/templates/catalog/product_create.html`
- `catalog/templates/catalog/product_create_success.html`
- `FreshMarket/urls.py`, `FreshMarket/settings.py`
- `catalog/services/revisions.py`, `catalog/services/signed_product_create.py`

The route is `/catalog/products/create/`. It creates a Catalog Product identity, not a store inventory Product.

Retry intent behavior:
1. Generate UUIDv4 before the first form submission.
2. Persist the intent in server-side DB-backed Django session state; the browser receives only the opaque ID.
3. Support multiple open form intents within the same session.
4. Preserve the same ID on form refresh and retry.
5. Bind the intent to the authenticated actor and the first submitted Category before calling Product-create.
6. Reject reuse of the same ID with a different Category.
7. Pass the same ID to `create_product()`; when signed creation is enabled, missing `command_id` is rejected rather than silently replaced.
8. Keep the intent after a successful response so a browser resubmission after a lost response can replay the same database outcome.

The route returns HTTP 503 while `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0`. The existing `stores.add_product` and `stores.product_edit` paths are not repurposed or connected to Catalog Product identity creation.

### Runtime privilege dependency

The session store is explicitly configured as Django's database-backed session engine. The real-schema Runtime acceptance test now exercises the form and retry path under `SESSION AUTHORIZATION pinmarket_runtime`. This must prove that the deployed Runtime identity already has the required session-table privileges. No session-table grant or other role/grant change is included in this code batch. If the test shows missing privileges, stop and obtain a separate least-privilege authorization before changing grants or selecting a separate session store.

## 4. Tests added/updated

- Signer seed-file ownership, mode, symlink and hard-link tests.
- Unix socket signing round-trip, wrong peer UID and operation rejection tests.
- Signed adapter tests for isolated signer invocation, mandatory caller command ID, replay identity derivation and no retry on database errors.
- Catalog form tests for server-side intent persistence, refresh stability, multiple form intents, retry identity and changed-payload rejection.
- Real PostgreSQL 18 / real Django-migrated schema adapter probe extended to start a separate-UID synthetic signer and exercise the actual Catalog form, session persistence and replay under Runtime identity.
- F1 workflow updated to run the new targeted Django tests.

**CI status:** pending verification on the final implementation commit. No test is declared passed by this report.

## 5. Safety and acceptance state

- `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=0` remains mandatory.
- No production/Staging key or seed was generated or used.
- No SQL, Django migration, role/grant, ownership, D4, provider, infrastructure or deployment change was made.
- B5 is code-implemented at the local signer boundary but not operationally provisioned or rehearsed.
- B8 has a concrete Catalog form and server-side retry-intent implementation; acceptance remains dependent on the real-schema Runtime test, including session-store privileges.
- B9 remains OPEN and is not part of this implementation batch.

Do not enable the Feature Flag or claim B5/B8 closure until CI and all separate Staging/security gates pass.
