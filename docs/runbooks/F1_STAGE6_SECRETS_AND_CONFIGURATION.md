# F1 Stage 6 — Secrets, Keys and Environment Configuration (Staging)

> Readiness document. **No value below is a real secret.** Secrets are never committed, printed in CI logs, put in shell history or pasted in tickets.
> Feature Flag stays **OFF**. Names come from the repository. This inventory is subordinate to the owner-approved B5 signing-isolation decision; the older app-environment signer configuration is superseded.

## 1. Inventory
| Item | Kind | Used by | Where it lives in Staging | Notes |
|---|---|---|---|---|
| Bootstrap superuser credentials (`PGUSER`/`PGPASSWORD` or `.pgpass`) | Secret | Operator running the Installer | Operator's secret manager, short-lived, not on app hosts | Never an application credential; revoke after the change window |
| `pinmarket_migrator` password | Secret | `manage.py migrate` | Secret store; injected only for the migration job | LOGIN role, member of `pinmarket_owner` with SET only |
| `pinmarket_runtime` password (`DB_PASSWORD` of the app) | Secret | Application processes | Secret store -> environment | LOGIN role; the only privileges it has are listed in the census |
| `pinmarket_key_operator` password (optional LOGIN role, member of `pinmarket_key_admin`) | Secret | Key ceremony only | Secret store, enabled only during the ceremony | Created by ops, not by the Installer |
| `CATALOG_SIGNING_PRIVATE_KEY_HEX` | **Secret (64 hex = 32-byte Ed25519 seed)** | Dedicated signing component only | Secret Manager -> protected file/mount or in-memory retrieval for the dedicated signer identity | Never inject into Django Web Workers, the Runtime DB identity, general application environment, CI or shell; unique Staging key, never reused in Production |
| `CATALOG_SIGNING_KEY_ID` | Config (non-secret id) | Dedicated signing component; must equal the registered public-key id | Signer-only configuration | e.g. `staging-2026-11-a`; unique, never reused after revoke |
| Ed25519 **public** key + validity window | Public data | `register_public_key` | Change record + `catalog_security.public_keys` | Safe to store; keep fingerprint in the record |
| `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED` | Config | Application | Environment | **`0`**. Default is also `0` |
| `DJANGO_SECRET_KEY` | Secret | Django | Secret store | Staging-specific |
| `DB_NAME`, `DB_HOST`, `DB_PORT`, `DB_USER` | Config | Application/migration | Environment | App `DB_USER` is `pinmarket_runtime` |
| pgsodium server key material / `getkey` script | **Secret (server side)** | pgsodium (not used by the signed path to sign; loaded because the extension is preloaded) | DBA-managed on the DB host, outside the repository | Provider-specific; confirm for managed PostgreSQL (Blocker B2) |

## 2. PostgreSQL server settings required
* `shared_preload_libraries` includes `pgsodium`; `pgsodium.enable_event_trigger = off`; restart is needed to load it. Provider support must be confirmed under B2 before provisioning.
* Installer v5 owns and verifies the exact pgsodium ACL contract: PUBLIC receives no schema USAGE / function EXECUTE; `pinmarket_verifier` receives only the required verification function access. **Do not add manual pgsodium grants** to compensate for a provider mismatch.
* PostGIS and pgsodium package availability is checked by the read-only B2 preflight; after approved installation, verify both entries in `pg_extension` and record exact versions. `SELECT postgis_version()` must succeed.
* `pg_hba`/network: only approved application, signer and operator hosts may connect; `pinmarket_*` NOLOGIN roles cannot log in at all.

### B10 clock requirement
Run `ops/catalog_security_installer/staging/clock_check.py --samples 7 --max-skew 1.0` from every application host and the dedicated signing-component host against the Staging DB. Record median skew and round-trip time, then separately verify positive NTP synchronization using `chronyc tracking`, `timedatectl`, or authoritative provider evidence. A zero exit from the skew script alone does not prove NTP synchronization.

## 3. Key ceremony (Staging) **[APPROVAL]**
1. Two independent operators plus an observer conduct the ceremony on a trusted workstation (not CI, not a Web Worker host). Generate a 32-byte seed with a CSPRNG. Derive the public key with the project signer or an RFC 8032 implementation; record the SHA-256 fingerprint.
2. Put the seed in the platform Secret Manager under a versioned name. Grant read access only to the dedicated non-human signer identity; deliver it through a protected file/mount or in-memory retrieval. Set `CATALOG_SIGNING_KEY_ID` in signer-only configuration. Destroy transient workstation copies.
3. As the key operator: `SELECT catalog_security.register_public_key('<key_id>', '\x<32-byte public key>', '<not_before>', '<not_after>', '<reason>');` then `SELECT catalog_security.transition_key_status('<key_id>', 'ACTIVE', '<reason>');`.
4. Verify with `SELECT key_id, status, not_before, not_after FROM catalog_security.public_keys;` and record the audit rows.
5. Rotation: register the next key (new id), activate it, switch the dedicated signer secret, then `RETIRING` the old key; `REVOKED` only for compromise (rollback R-2).
**Never** put the seed into the database, a migration, a fixture, CI variables of this workflow, or a log.

## 4. Handling rules
* Signing seeds reach only the dedicated signer through protected file/mount or in-memory retrieval. Do not use process environment variables for the seed. No `.env` file is committed; `.gitignore` must keep covering local env files.
* Logging: the adapter and signer must not log the seed, signatures' private inputs or envelopes' secrets. Review log configuration before Staging traffic.
* Access: the seed is readable only by the dedicated signing-component identity. Django Web Workers, Runtime DB identity and general application processes must not read or hold it. Operators/DBAs do not need routine seed access after the ceremony.
* Audit: every secret creation/rotation is recorded in the change record with who/when; key status changes are audited by the database (`key_audit_log`).
* Separation: Staging and production never share any secret, key id, or database role password.


## 5. Independent revocation authority — architecture approved; trust bootstrap proposal pending (DM-108 / DM-109)

The owner approved the independent append-only revocation journal, authority-signed snapshots and external recovery gate (DM-108). The authority snapshot-signing key is a distinct key purpose; it must not be the Product-command signing key or be accessible to the dedicated Product signer. The authority snapshot-signing key is a distinct key purpose; it must not be the Product-command signing key or be accessible to the dedicated Product signer.

Trust bootstrap and authority-key custody remain a proposal only (DM-109). No provider, storage mechanism, authority key, root trust anchor, trust bundle or operator workflow has been selected. Do not create credentials, secrets, buckets, services or keys from these documents. See `docs/design/F1_STAGE8_B9_INDEPENDENT_REVOCATION_AUTHORITY_PROPOSAL.md` and `docs/design/F1_STAGE8_B9_TRUST_BOOTSTRAP_AND_AUTHORITY_KEY_CUSTODY_PROPOSAL.md`.
