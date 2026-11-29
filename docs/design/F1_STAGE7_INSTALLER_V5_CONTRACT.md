# F1 Stage 7 — Installer v5 contract

Status: **FUNCTIONALLY VERIFIED on PostgreSQL 18 and the real Django-migrated schema; synthetic and real-schema CI jobs passed on commit `0c14fe6`.** Local PostgreSQL 18 Django/adapter verification also passed. No real Staging/Production database was touched.
Authority: Frozen Design v4.1 and Amendment 001 are unchanged. Owner decisions **F-A** and **F-B** (2026-11-28) are the source of the two functional changes below.
Feature Flag `CATALOG_SIGNED_PRODUCT_CREATE_ENABLED` stays **OFF**. D4 (Runtime INSERT revocation) is **not executed**. No real Staging / Production database was touched.

## 1. Scope

Installer v5 = Installer v4 **plus exactly two contractual changes** and the upgrade path that carries a healthy v4 estate to v5:

| | Change | Source |
|---|---|---|
| F-A | The pgsodium hardening is part of the Installer contract (ACL is installed, verified exactly and any deviation is drift) | owner decision F-A |
| F-B | `verify` accepts, for exactly five CHECK constraints, exactly one reviewed alternative deparsing produced by `pg_restore`; every other difference stays drift | owner decision F-B |

Nothing else changes: ownership model, SECURITY DEFINER functions, `search_path`, table ACLs, ledgers, key registry, audit tables, Runtime API (`consume_signed_command` only) are the v4 ones.

## 2. Versioning and immutability

* `manifest.json` is the current (v5) manifest. `manifest_v4.json` is the v4 manifest, **byte-identical** to the v4 `manifest.json` as committed at `b689c78`; `manifest_v1/v2/v3.json` are untouched. A test pins `manifest_v4.json` to the frozen fixture `tests/fixtures/installer_v4/manifest.json` and to a hash prefix.
* The v4 package (manifest + its three SQL files + `manifest_v3.json`) is frozen as the fixture `tests/fixtures/installer_v4/`, exactly as v3 and v2 were, so that the upgrade is tested against a genuine v4 estate.
* v5 pins `previous_manifest_sha256` = canonical SHA-256 of `manifest_v4.json`; a missing or altered previous manifest is a package failure (fail closed) — unchanged mechanism, tested again for v5.

## 3. Upgrade v4 → v5

`install` on a database whose latest `installer_state` row is version 4 enters mode `upgrade`:

1. Preconditions (unchanged): superuser, PostgreSQL ≥ 16, the installed manifest checksum equals the pinned v4 checksum, no unapproved role-level config or event trigger, domain tables present, etc.
2. **Pre-upgrade verification of the installed state against the pinned v4 manifest, before any DDL/DCL.** Any drift ⇒ `VERIFY FAILED` ⇒ nothing is changed (no repair, no hardening, no state row).
3. `apply_v5` (F-A): preconditions on pgsodium, then `REVOKE USAGE, CREATE ON SCHEMA pgsodium FROM PUBLIC`, `REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA pgsodium FROM PUBLIC`, `GRANT USAGE ON SCHEMA pgsodium TO pinmarket_verifier`, `GRANT EXECUTE ON FUNCTION pgsodium.crypto_sign_verify_detached(bytea,bytea,bytea) TO pinmarket_verifier`.
4. `apply_v4` is **skipped** (`pm.from_version >= 4`): v4 objects are verified, never re-applied.
5. One append-only `installer_state` row (version 5, manifest checksum).
6. **Final full verification against the v5 manifest.** Any violation ⇒ exception.

All steps run in the Installer's single `psql --single-transaction`: a failure at any point rolls back **everything**, including the REVOKEs/GRANTs. Fresh installs (mode `apply`) run the same `apply_v5` before `apply_v4` so that v4's "verifier can execute the verification function" precondition holds on the Installer's own grants.
Re-running v5 on a v5 estate is mode `skip`: verify only, no change, no new state row (idempotent). A v4 package against a v5 estate is refused ("installed version is newer").

No ledger, key registry, audit or `installer_state` row is deleted, rebuilt or modified; the upgrade issues no DML on them.

## 4. F-A — pgsodium ACL contract

Installed by `apply_v5`; verified by the manifest section `extension_acl` and by `role_state` entries.

| Principal | Schema `pgsodium` | Functions in `pgsodium` | Relations in `pgsodium` |
|---|---|---|---|
| PUBLIC | nothing (no USAGE, no CREATE) | **no EXECUTE on any function** (dynamic scan of *all* functions, so a function added by an extension update is caught) | nothing |
| `pinmarket_verifier` | `USAGE` (no grant option) | `EXECUTE` on `crypto_sign_verify_detached(bytea,bytea,bytea)` only (no grant option) | nothing |
| every other `pinmarket_*` role incl. Runtime | **effectively denied** (`has_schema_privilege` / `has_function_privilege`, PUBLIC- and membership-aware) | denied | — |
| extension's own roles (`pgsodium_keyholder/keyiduser/keymaker`) and superusers | not touched; the explicit grants the extension gave them are preserved (tested) | idem | idem |
| any other grantee | drift | drift | drift |

`verify` additionally: checks that no `pg_default_acl` entry in schema `pgsodium` grants to PUBLIC; keeps the v4 crypto prerequisites (extension present, `pgsodium.enable_event_trigger = off`, verification function present, verifier effective privilege, RFC 8032 known-answer test).
Drift after `ALTER EXTENSION pgsodium UPDATE` (or `DROP/CREATE EXTENSION`) is detected because the function/relation checks are **dynamic**, not a frozen list; the Installer never repairs — the operator re-runs `install` after review (see runbook).

The Stage 6 rehearsal script `staging/pgsodium_hardening_v1.sql` is **superseded** (header added). A v4 estate hardened by that script is *drift* of v4 and the upgrade fails closed (tested).

**O-7.1 (owner-approved, 2026-11-29) — supported pgsodium scope.** Least privilege is preserved. F1 supports **only** the pgsodium capability it requires: `crypto_sign_verify_detached(bytea, bytea, bytea)` for `pinmarket_verifier`. The extension's internal roles (`pgsodium_keyholder`, `pgsodium_keyiduser`, `pgsodium_keymaker`) receive **no** compensating or additional grants. Measured consequence (PG16, pgsodium 3.1.11): they keep their explicit ACL entries but lose the schema `USAGE` and the PUBLIC-derived function `EXECUTE` (effective functions 157->84, 132->59, 177->104), so pgsodium's own key-management features (server keys, TCE, key-id/key-holder roles) are **explicitly outside the F1 support scope and are not usable in a database managed by Installer v5**. This is a documented limitation, not a defect; it does not disable or alter any extension internals beyond the approved ACL contract. Supporting those features would require a new owner decision and an exact allow-list in a later manifest version.

**O-7.2 (resolved) — function identity.** The verifier's function is identified by catalog metadata, never by argument names: schema + function name + argument count and **types in order** (`oidvectortypes(proargtypes)`) + return type + `prokind`/language/returns-set + `SECURITY INVOKER` (`prosecdef = false`) + no function-level `proconfig` (search_path/GUC) + owner is a superuser + membership in the pgsodium extension (a look-alike function is rejected and never executed). Manifest section `crypto.function_contract`. The verifier's privilege string uses the type-only rendering for `pgsodium` functions (`function pgsodium.crypto_sign_verify_detached(bytea, bytea, bytea):EXECUTE`), so a pgsodium version with different parameter names produces **no** false drift, while a different type, order, return type, schema, name, owner, security property or ACL still fails. The ACL contract is verified independently (`extension_acl`, `role_state`, effective denials). The known-answer test only runs after the contract passes. No fallback matching exists. (Other `volatility`/`strict`/`parallel` properties are deliberately not part of the contract: they are not security properties and would create false drift across pgsodium versions.)

## 5. F-B — restore-form allow-list contract

`pg_restore` re-parses CHECK expressions and flattens nested `AND`. PostgreSQL provides no canonicalisation API for constraint expressions, so a general normaliser (regex, paren stripping) is **not** used. Instead manifest v5 carries `restore_equivalent_constraints`: exactly **five** entries `{table, name, def, equivalent_defs:[one string]}`:

`command_ledger.command_ledger_payload_check`, `command_ledger.command_ledger_target_check`, `command_outcomes.command_outcomes_result_check`, `key_audit_log.key_audit_log_reason_check`, `nonce_ledger.nonce_ledger_scope_check` (five constraints in **four** tables; the earlier "four" counted tables).

A constraint is accepted in its alternative form **only if** all hold: same table and name, `contype = 'c'`, the actual definition is *literally* listed for that (table, name), and the entry's canonical `def` is *literally* the one the manifest expects. Anything else (any other constraint, any other text, an approved form on the wrong name, an unlisted but logically equivalent form such as a different operand order) remains drift. The allowance applies identically when the previous (v4) state is verified before an upgrade, so a *restored* v4 estate can be upgraded; the frozen v4 package itself keeps its old behaviour (immutable).
Each accepted constraint is reported on stderr (`VERIFY NOTE: …`), so the audit trail shows that a restore-normalised form was used.
Proof that each pair is the same logic: a test-only boolean-structure parser shows the two texts differ only by `AND` associativity and that the multiset of leaf comparisons is identical (the Installer never parses expressions).

## 6. `verify`

Read-only (`SET TRANSACTION READ ONLY`), never repairs, lists every violation. Unchanged guarantees: exact ownership, SECURITY DEFINER flags, `search_path`, per-role exact explicit privileges and closed memberships, function bodies by hash, constraint/index/column definitions, installer-state consistency. New in v5: the `extension_acl` section, the pgsodium privileges in the verifier's exact set, pgsodium denials for all other roles, the F-B allow-list.

## 6a. Privilege census

`staging/privilege_census.sql` becomes **strict automatically** when the installed version is ≥ 5 (PUBLIC exposure of pgsodium is a violation, not a WARNING). The optional `-v require_pgsodium_hardened=1` is kept for v4 estates.

## 7. Compatibility and risks

* (O-7.2 resolved) argument names are not part of any identity or privilege string for pgsodium. PostgreSQL 18 + pgsodium 3.1.11 is the CI baseline; **not yet run for v5**.
* Known limits of the ACL scan: PUBLIC `USAGE` on pgsodium *types* (a PostgreSQL default that grants no function or data access) is not inspected; superuser grantees are tolerated (a superuser needs no grant). The Installer does not set default privileges to *prevent* future PUBLIC grants (that would be an unapproved mechanism); it *detects* them.
* There is no deterministic fault-injection point between the REVOKEs and the GRANTs of `apply_v5`; rollback of that window rests on the single-transaction mechanism, proven at three other boundaries (see the upgrade and rollback report).
* The textual restore forms were extracted on PostgreSQL 16. The parser behaviour was additionally exercised through the PostgreSQL 18 v5 CI suite; the restore tests assert the real restored text against the allow-list, so a difference fails loudly rather than being tolerated.
* No ledger/registry data is touched; rollback of the *database* remains the documented R-3 restore (see the upgrade and rollback report).

## 8. Verification record (2026-11-29)

- GitHub Actions synthetic-schema v5 suite: **349 tests, 347 passed, 2 skipped, 0 failures/errors**.
- GitHub Actions real Django-migrated schema suite: **299 tests, 283 passed, 16 skipped, 0 failures/errors**.
- Local PostgreSQL 18: `manage.py check` **passed**; targeted Django security/product-create suite **14/14 passed**; independent Ed25519 signer cross-check **passed**; real Django migrations completed as `pinmarket_migrator` -> `pinmarket_owner`; real-schema Django adapter **2/2 passed**.
- Protected databases remained present with unchanged ownership: `f1stage7_preflight_preserved` (postgres), `f1stage7_synthetic_template_backup` (pinmarket_owner), `pm_f1_template` (pinmarket_owner).
- Temporary `postgres` and `pinmarket_migrator` passwords used for local verification were cleared after testing.
- Git remained clean at commit `0c14fe614c52fb710a7779d420919c4952c088f7` during local verification.
- The GitHub `django-tests` job did not reach its test commands because the runner failed while obtaining/building PostGIS (HTTP/2 download failure). This is an environment/setup failure, not a product-test failure. The equivalent local PostgreSQL 18 Django and adapter checks passed.
- The 16 real-schema skips are environment/scope separation: the real-schema harness intentionally excludes tests requiring the synthetic-only fixture or Django-only setup; no skipped test is being counted as a failure.

## 9. Out of scope (unchanged)

Feature Flag ON, D4, Runtime INSERT revocation, caller changes for `create_product`, real Staging/Production, merge/PR/deploy.
