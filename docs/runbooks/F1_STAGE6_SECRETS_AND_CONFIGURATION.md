# F1 Stage 6 — Secrets, Keys and Environment Configuration (Staging)

> Readiness document. **No value below is a real secret.** Secrets are never committed, printed in CI logs, put in shell history or pasted in tickets.
> Feature Flag stays **OFF**. Names come from the repository (`FreshMarket/settings.py`, `catalog/security/signing.py`, `ops/catalog_security_installer`).

## 1. Inventory
| Item | Kind | Used by | Where it lives in Staging | Notes |
|---|---|---|---|---|
| Bootstrap superuser credentials (`PGUSER`/`PGPASSWORD` or `.pgpass`) | Secret | Operator running the Installer | Operator's secret manager, short-lived, not on app hosts | Never an application credential; revoke after the change window |
| `pinmarket_migrator` password | Secret | `manage.py migrate` | Secret store; injected only for the migration job | LOGIN role, member of `pinmarket_owner` with SET only |
| `pinmarket_runtime` password (`DB_PASSWORD` of the app) | Secret | Application processes | Secret store -> environment | LOGIN role; the only privileges it has are listed in the census |
| `pinmarket_key_operator` password (optional LOGIN role, member of `pinmarket_key_admin`) | Secret | Key ceremony only | Secret store, enabled only during the ceremony | Created by ops, not by the Installer |
| `CATALOG_SIGNING_PRIVATE_KEY_HEX` | **Secret (64 hex = 32-byte Ed25519 seed)** | Application signer (`Ed25519CommandSigner.from_settings`) | Secret store -> environment of the app only | Must be unique to Staging; never reused in production |
| `CATALOG_SIGNING_KEY_ID` | Config (non-secret id) | Signer; must equal the registered key id | Environment | e.g. `staging-2026-11-a`; unique, never reused after revoke |
| Ed25519 **public** key + validity window | Public data | `register_public_key` | Change record + `catalog_security.public_keys` | Safe to store; keep fingerprint in the record |
| `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED` | Config | Application | Environment | **`0`**. Default is also `0` |
| `DJANGO_SECRET_KEY` | Secret | Django | Secret store | Staging-specific |
| `DB_NAME`, `DB_HOST`, `DB_PORT`, `DB_USER` | Config | Application/migration | Environment | App `DB_USER` is `pinmarket_runtime` |
| pgsodium server key material / `getkey` script | **Secret (server side)** | pgsodium (not used by the signed path to sign; loaded because the extension is preloaded) | DBA-managed on the DB host, outside the repository | Provider-specific; confirm for managed PostgreSQL (Blocker B2) |

## 2. PostgreSQL server settings required
* `shared_preload_libraries` includes `pgsodium`; `pgsodium.enable_event_trigger = off`; restart is needed to load it.
* `PGSODIUM` must be usable by `pinmarket_verifier` (the Installer verifies this and grants nothing on pgsodium; the DBA grants it as part of provisioning if the platform does not already).
* `pg_hba`/network: only the application and operator hosts may connect; `pinmarket_*` NOLOGIN roles cannot log in at all.

## 3. Key ceremony (Staging) **[APPROVAL]**
1. On a trusted operator workstation (not CI, not an app host) generate a 32-byte seed with a CSPRNG. Derive the public key with the project signer or any RFC 8032 implementation; record the SHA-256 of the public key.
2. Put the seed in the secret store under a versioned name; set `CATALOG_SIGNING_KEY_ID` to the key id. Destroy the workstation copy.
3. As the key operator: `SELECT catalog_security.register_public_key('<key_id>', '\x<32-byte public key>', '<not_before>', '<not_after>', '<reason>');` then `SELECT catalog_security.transition_key_status('<key_id>', 'ACTIVE', '<reason>');`.
4. Verify with `SELECT key_id, status, not_before, not_after FROM catalog_security.public_keys;` and record the audit rows.
5. Rotation: register the next key (new id), activate it, switch the app secret, then `RETIRING` the old key; `REVOKED` only for compromise (rollback R-2).
**Never** put the seed into the database, a migration, a fixture, CI variables of this workflow, or a log.

## 4. Handling rules
* Secrets reach the process through the platform secret store/environment injection; no `.env` file is committed. `.gitignore` must keep covering local env files.
* Logging: the adapter and signer must not log the seed, signatures' private inputs or envelopes' secrets. Review log configuration before Staging traffic.
* Access: the seed is readable only by the application runtime identity; the operator/DBA do not need it after the ceremony.
* Audit: every secret creation/rotation is recorded in the change record with who/when; key status changes are audited by the database (`key_audit_log`).
* Separation: Staging and production never share any secret, key id, or database role password.
