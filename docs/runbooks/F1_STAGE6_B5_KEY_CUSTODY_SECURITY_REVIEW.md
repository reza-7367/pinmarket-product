# F1 Stage 6 / B5 — Signing-key custody: Phase-1 security review

Scope: the Ed25519 key that signs product-create commands, verified in the database with pgsodium (`crypto_sign_verify_detached`).
This document contains **no secret and no example seed**. In Staging only the procedure is rehearsed; no real production secret is created or entered.
Status: **PROPOSED — requires owner sign-off.** Nothing here is implemented as automation.

## 1. Seed (private key) location
- The seed exists only on the signing side; the database stores **public keys only** (`register_public_key`).
- Phase-1 recommendation: generated offline (or in a KMS/HSM that can sign without exporting), held in the platform secret manager; **never** in the repository,
  CI variables, container images, `.env` committed files, or the database.
- Test seeds in the repository are synthetic and never valid for any real environment; environments must use different keys (Staging key ≠ Production key).

## 2. Process / user with access
- Only the signing service identity (a dedicated, non-human, non-Runtime-DB identity) reads the seed at start-up/sign time.
- Human access: break-glass only, two-person rule, logged. The Runtime DB role holds no seed and cannot register keys; key administration is a separate
  NOLOGIN-owned path (`pinmarket_key_admin` membership granted `SET TRUE, INHERIT FALSE`).
- Django web workers must not hold the seed unless the signing step lives in them; if it does, that is an accepted Phase-1 limitation to be removed.

## 3. Leakage prevention (logs, environment dumps)
- Inject via secret manager file/mount or in-memory fetch; avoid process-environment variables (visible in `/proc`, crash dumps, `printenv`, CI debug).
- Never log request signing material; add a log-scrubbing test for the seed pattern and for `signature`/`seed`/`private` field names.
- CI: only synthetic seeds; secret scanning (e.g. gitleaks-class) on push; no `set -x` around key handling.
- Core dumps disabled for the signing process; swap encrypted or disabled.

## 4. Rotation / revocation (mechanism PROVEN in `test_stage6_drills.py`)
- Rotation: register new key (`PENDING`→`ACTIVE`), move the old key to `RETIRING` (still verifies in-flight commands until its window ends), then `RETIRED`.
- Revocation: `REVOKED` is one-way and immediately stops verification; `key_audit_log` records every transition (3 rows per key in the drill); the audit table is append-only.
- Proven on a **disposable** restored copy; not yet performed on real Staging.

## 5. Compromise response
1. Declare incident; set Feature Flag OFF (legacy path, no signed creates).
2. `REVOKE` the compromised key id in the DB (effective immediately); confirm with a signed command that must now be rejected.
3. Generate and register a new key under the ceremony (section 7); rotate the signing identity's secret.
4. Review `key_audit_log` and the command ledger for commands signed since the suspected compromise; reconcile Products created.
5. Post-incident: root cause, update this document.
Note: a revoked key cannot be "un-revoked"; recovery is always a new key.

## 6. Backup / restore implications
- Backups contain public keys, statuses and the audit log — **not** seeds. A restore therefore cannot resurrect a signing capability.
- A restored copy may contain keys that were revoked later in production: after any restore, **re-apply revocations from the audit/incident record before enabling the flag**.
- Restore drill proved the round trip but also finding F-B: Installer v4 `verify` reports textual CHECK parenthesisation drift on a restored copy (see rollback doc).
- Seed backup is the secret manager's responsibility (encrypted, access-logged, separate from DB backups).

## 7. Key ceremony (rehearse in Staging with a throw-away key; never with production material)
1. Participants: two named operators + an observer; clean, trusted host; screen/clock recorded.
2. Generate the keypair; compute the public-key fingerprint; store the seed in the secret manager; destroy local copies.
3. Register the **public** key with `register_public_key(key_id, pk, valid_from, valid_to, reason)`; activate.
4. Verify end-to-end with one signed command; verify that a wrong-key command is rejected.
5. Record: key id, fingerprint, operators, time, ticket. Rehearsal key is revoked at the end and the revocation verified.

## 8. Audit trail
- DB: `key_audit_log` (append-only, proven), command ledger (every consumed command), PostgreSQL logs for role changes.
- Platform: secret-manager access logs (who read the seed, when), CI/CD logs, ceremony record.
- Alert (B7, still open) on: key status transitions outside change windows, seed reads by unexpected identities, signature-verification failures spike.

## 9. Open decisions for the owner
O-1 where signing runs (dedicated service vs. web worker); O-2 KMS/HSM vs. secret manager; O-3 key validity window length and rotation cadence;
O-4 who the two ceremony operators are; O-5 retention of `key_audit_log`.
