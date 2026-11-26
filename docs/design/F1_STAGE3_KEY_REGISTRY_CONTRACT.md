# F1 Stage 3 — Signing-Key Registry / Installer v2 (contract)

Status: implemented on `feature/f1-provisioning-installer`; evidence = disposable-DB tests only (not production proof).
Does not modify the frozen design (v4.1) or Amendment 001. No cryptography here (Stage 5).

## Schema (`catalog_security`, owner `pinmarket_verifier`)
- `public_keys`: `key_id` PK (`^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`), `algorithm` = 'Ed25519', `public_key` bytea (32 bytes, non-zero, UNIQUE), `status` PENDING|ACTIVE|RETIRING|REVOKED, `not_before`/`not_after` (not_before < not_after), `registered_at`, `activated_at`, `retired_at`, `revoked_at` (set only with their own transition).
- `key_audit_log` (append-only): `audit_id` identity PK, `key_id` FK RESTRICT, `operation`, `old_status`, `new_status`, `reason` (1..500, non-blank), `public_key_sha256`, `operator_session_user`, `client_addr`, `backend_pid`, `txid`, `occurred_at`.
- Lifecycle: PENDING→ACTIVE|REVOKED, ACTIVE→RETIRING|REVOKED, RETIRING→REVOKED. REVOKED is terminal. Several ACTIVE keys may coexist (rotation overlap). Activation requires `not_after > now()`.

## Enforcement
- Row guard trigger on `public_keys`: identity/material/validity immutable; graph enforced; DELETE rejected; no-op updates rejected.
- `append_only_guard_fn` blocks UPDATE/DELETE/TRUNCATE on `key_audit_log` and TRUNCATE on `public_keys`.
- Deferred constraint trigger `public_keys_audit_pairing`: a key change cannot commit without a matching audit row of the same `txid_current()`, key, new status and operation → key change and audit are atomic; direct DML (even superuser) fails at commit.
- API: `register_public_key(...)` and `transition_key_status(...)`, SECURITY DEFINER, pinned `search_path`, `REVOKE ALL FROM PUBLIC`, EXECUTE only for `pinmarket_key_admin`; both re-check `pg_has_role(session_user, 'pinmarket_key_admin', 'MEMBER')`. Transition takes `FOR UPDATE` on the key row (serialises races). Errors: 42501 / 22023 / 23514 / P0002 / 23505.

## Privilege boundary
Tables have empty ACLs. `pinmarket_key_admin` has schema USAGE + EXECUTE on the two functions only. Runtime, migrator and history-writer have nothing (listed as "denied" in the manifest). Optional operator pattern: `GRANT pinmarket_key_admin TO <operator> WITH ADMIN FALSE, INHERIT FALSE, SET TRUE` (operator must `SET ROLE`; audit records `session_user`). Installer creates no LOGIN role and no membership.

## Installer v2
Manifest version 2 pins `previous_manifest_sha256` of `manifest_v1.json`. Modes: apply (fresh), upgrade (installed state must be exactly pinned v1; verified against `manifest_v1.json` BEFORE any DDL; v1 objects never re-applied), skip (same version: verify only). Drift in v1 state, wrong checksum, tampered previous manifest, or newer-than-package state → refused without change. Verify gained `table_defs` (columns, constraints, indexes, relkind/RLS), trigger deferrability, exact function/ACL/ownership/privilege census.

## Security gate (post-Stage 3 review)
Finding (test-proven on PG16): with the tables owned by `pinmarket_verifier`, a session as that role could INSERT/UPDATE a key row plus a forged, matching `key_audit_log` row in one transaction and COMMIT — the pairing trigger checks that an audit row exists, not who wrote it. Cause (PostgreSQL): an owner has all DML privileges implicitly, and a SCHEMA owner may additionally DROP any object in the schema and CREATE look-alike tables (so the verifier, owner of `catalog_security`, could even replace the registry).
Fix (v2 amended before any real deployment; `manifest_v1.json` untouched): new NOLOGIN role `pinmarket_key_registry` (no members, no memberships) owns the schema, both key tables, the key sequence, the pairing function and the two API functions; the verifier keeps schema USAGE and owns only `installer_state` and the INVOKER guard functions, with no privilege on the key tables or API. Defence in depth: BEFORE INSERT/UPDATE/DELETE identity triggers reject any writer whose `current_user` is not `pinmarket_key_registry` (this stops a superuser that has not deliberately `SET ROLE`d). Upgrade: the roles phase adds the new role; the pre-upgrade verification of the v1 state tolerates exactly the roles that exist only in the new manifest.
Residual (explicit, test-pinned): a PostgreSQL superuser can `SET ROLE pinmarket_key_registry` or disable triggers; superusers are outside this threat model. Stage 5 `verify_and_parse` must be granted SELECT on `public_keys` only (never DML) by the registry role.

## New decisions (none conflicts with Frozen/Amendment 001)
- D-S3-1 Key registry lives in `catalog_security`, owned by the verifier role.
- D-S3-2 Audit pairing by deferred constraint trigger on `txid_current()`.
- D-S3-3 Multiple ACTIVE keys allowed; REVOKED terminal.
- D-S3-4 Upgrades only from the pinned previous manifest, verified first.
- D-S3-5 Operator identity = `session_user`, membership checked in-function.
- D-S3-6 Expired keys cannot activate but can be revoked.
- D-S3-7 Key material is never returned by the API.
- D-S3-8 Sole writer/owner of schema + key objects = `pinmarket_key_registry` (separate from the verifier); identity triggers on `current_user`.
- D-S3-9 A manifest may add roles; the upgrade pre-verification tolerates only roles new in the current manifest.

## Stage 5 hooks / limitations
`verify_and_parse` will read `public_keys` as verifier-owned SECURITY DEFINER code and accept ACTIVE/RETIRING keys within `[not_before, not_after]`. Not implemented: crypto, ledgers, consume. Constraint deparse text is compared against the manifest; PG18 CI is the arbiter. Tests ran on PG16 locally; PG18 CI pending at time of writing.
