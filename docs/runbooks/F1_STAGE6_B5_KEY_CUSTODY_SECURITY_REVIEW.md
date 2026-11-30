# F1 Stage 6 / B5 — Signing-key custody: Phase-1 security review

Scope: the Ed25519 key that signs product-create commands, verified in the database with pgsodium (`crypto_sign_verify_detached`).
This document contains **no secret and no example seed**. In Staging only the procedure is rehearsed; no real production secret is created or entered.
Status: **OWNER-APPROVED ARCHITECTURE BASELINE (2026-11-30); operational implementation and Staging rehearsal remain OPEN.** Nothing here is implemented as automation.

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

## 9. Owner decisions — approved 2026-11-30

The following decisions are approved as the F1 architecture baseline. Approval does not assert that the signer, secret manager, ceremony, or alerting has been implemented.

| ID | Approved decision | Remaining implementation/evidence |
|---|---|---|
| B5-D1 — signing boundary | Signing runs in a dedicated process/component with its own non-human identity, separate from Django Web Workers and the Runtime DB identity. This may be a separately isolated process in the same deployment; a network microservice is not required. Web Workers do not read or hold the private seed. | Define authenticated request/response protocol, process isolation, deployment identity and failure behavior; prove no key access from web/runtime identities. |
| B5-D2 — key storage | Phase 1 uses the platform Secret Manager, with retrieval through a protected file/mount or in-memory mechanism. Avoid process environment variables. KMS/HSM-backed non-exportable signing is a later hardening evaluation, not a Phase-1 prerequisite. | Select the actual provider and configure separate Staging/Production secrets. |
| B5-D3 — ceremony control | Key generation, backup/recovery and rotation ceremonies require two independent operators plus an observer. Participants and evidence are recorded. | Name authorized people and rehearse with a throw-away Staging key. |
| B5-D4 — audit | key_audit_log remains append-only; no automatic deletion. Access is restricted. Key material and seeds are never recorded. | Define archival, backup, access review and any legally required retention exception; verify append-only ACLs and alerting. |
| B5-D5 — rotation | No arbitrary fixed rotation interval is selected now. Rotation timing will be set after command validity windows and operational rehearsal are established. Compromise revocation remains immediate and one-way. | Define validity windows, operational triggers and rotation runbook after rehearsal. |

### 10. Explicit non-decisions and safety boundary

- The two operator identities are not yet named.
- The Secret Manager vendor/product is not yet selected.
- A fixed key validity duration or calendar rotation cadence is not approved.
- KMS/HSM migration timing is deferred.
- The append-only rule does not authorize unlimited exposure: archival and access controls still need a documented policy.
- No production key may be used in rehearsal. Staging and Production keys must be distinct.
- Feature Flag remains OFF; no key provisioning, role/grant change, D4 revocation, deployment or production action is authorized by this architecture approval.


## 11. Source-level implementation gap (2026-11-30)

Read-only inspection of the current branch found that `catalog/security/signing.py` reads `CATALOG_SIGNING_PRIVATE_KEY_HEX` from Django settings, while `FreshMarket/settings.py` sources it from the process environment. This does not implement the approved dedicated non-human signer boundary or the approved Secret Manager protected file/mount/in-memory retrieval model. Treat B5 as architecture-approved but implementation-not-complete. Do not provision or enter a real key as a workaround. The gap must be resolved with a separately authorized signer-isolation implementation and negative identity/secret-leakage tests. See `docs/runbooks/F1_REPOSITORY_ARCHITECTURE_AND_IMPLEMENTATION_READINESS_AUDIT_2026-11-30.md`.


## 12. F1-P1 implementation update (2026-11-30)

A provider-neutral code implementation of the isolated signer boundary has been added. The web process no longer reads `CATALOG_SIGNING_PRIVATE_KEY_HEX`; `catalog/services/signed_product_create.py` now sends the canonical envelope through `catalog/security/signer_client.py` to the standalone `catalog/security/signer_daemon.py`. The daemon enforces a distinct OS UID, Linux peer-credential authentication, a signer-owned protected seed file, a narrow Product-create-only envelope contract and bounded local IPC. An example systemd unit is in `ops/signer/pinmarket-catalog-signer.service.example`.

This supersedes the earlier source-level finding in section 11 as a code change, but **does not close B5**: no real seed, Secret Manager, signer account, service deployment, provider, key ceremony or Staging rehearsal has been performed. CI uses only a synthetic key; verification is pending. See `docs/design/F1_P1_SIGNER_AND_PRODUCT_CREATE_IMPLEMENTATION.md`.
