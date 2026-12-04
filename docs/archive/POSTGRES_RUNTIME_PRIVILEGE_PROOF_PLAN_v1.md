# PinMarket — PostgreSQL Runtime Privilege Proof Plan v1

**Status:** Phase B candidate-mechanism CI proof executed — production acceptance incomplete; no application implementation authorization  
**Branch:** `architecture/reconciliation-v3.2`  
**Date:** 2026-11-21  
**Related design:** `POSTGRES_RUNTIME_PRIVILEGE_BOUNDARY_DESIGN_v1.md`

## 1. Purpose

Turn the Runtime privilege-boundary design into a reproducible, disposable PostgreSQL proof. This plan is intentionally stricter than a trigger-only test: it verifies the database's authenticated principals and effective privileges, then exercises the real migrated Catalog tables.

The proof must never connect to the developer's normal database, production, or any database containing user data.

## 2. Additional source findings confirmed during proof preparation

### 2.1 Both assignment creation and revocation must be isolated

- `grant_catalog_role()` creates `CatalogRoleAssignment` rows inside `catalog_assignment_write()`.
- `revoke_catalog_role()` updates an active assignment to inactive and writes revocation metadata, also inside `catalog_assignment_write()`.
- Migration `0020_catalog_scope_assignment_guards` makes assignment identity immutable, rejects deletion, and allows only a valid one-way revocation.
- Migration `0034_catalog_role_assignment_insert_guard` guards INSERT only and trusts the caller-settable transaction-local GUC.

Therefore the ordinary Runtime role must not receive INSERT, UPDATE, or DELETE on `catalog_catalogroleassignment`. SELECT may be granted if ordinary permission checks require it. The isolated governance principal needs only the exact write operations required by grant/revoke, subject to the existing triggers and constraints.

### 2.2 Audit and Outbox are part of the same consistency boundary

The current authorization services call `record_catalog_event()` after grant/revoke. That service atomically inserts an immutable `CatalogAuditEvent` and an idempotent `CatalogOutboxEvent` in the same Django transaction.

The eventual governance path must preserve atomicity across:
1. assignment grant or revocation;
2. immutable audit record;
3. outbox event.

The proof must not imply that granting Runtime unrestricted Audit/Outbox INSERT is an acceptable way to make Governance work. Runtime event-writing needs separate threat analysis because arbitrary SQL under Runtime could otherwise forge audit/outbox records. No grant is selected by this plan.

### 2.3 Bootstrap is a privileged operation

`catalog/management/commands/bootstrap_catalog_admin.py` creates the first global assignment and its audit/outbox records directly. It must be treated as a one-time deployment/break-glass operation, not as an ordinary web-runtime capability. The proof will explicitly verify that the Runtime identity cannot perform bootstrap writes.

### 2.4 Current services are synchronous in the Django process

`grant_catalog_role()` and `revoke_catalog_role()` currently perform authorization, assignment mutation, and audit/outbox writes synchronously using the caller's Django database connection. A separate database role alone cannot transparently preserve this behavior.

Before production implementation, a separately authenticated governance command path is required. It must not trust:
- actor IDs or role/scope values supplied by an arbitrary Runtime SQL session;
- caller-settable custom GUC values;
- unsigned/untrusted rows in a database outbox;
- a SECURITY DEFINER routine callable by Runtime with caller-controlled authorization parameters.

This proof plan does not choose or implement the command-authentication protocol.

## 3. Disposable proof topology

The proof environment will use a newly created, disposable PostgreSQL instance and database, with four distinct principals:

| Role | Login | Proof responsibility |
|---|---:|---|
| `pinmarket_owner` | No | Owns the disposable database schema and migrated objects |
| `pinmarket_migrator` | Yes | Applies Django migrations only after explicitly assuming the owner role |
| `pinmarket_runtime` | Yes | Represents ordinary Django runtime; must be denied privileged Catalog writes and DDL |
| `pinmarket_catalog_governance` | Yes | Represents the isolated privileged executor; may perform only the narrowly tested Catalog governance writes |

The bootstrap administrator used to create the disposable roles/database is an ephemeral local PostgreSQL administrator, not a project credential. No password is committed, printed, or stored in repository files.

The proof must bind the PostgreSQL port to loopback only, use a unique container/database name, avoid persistent Docker volumes, and include cleanup that removes only resources created by the proof itself. It must refuse to run if its target name/port or connection fingerprint does not match its own disposable environment.

## 4. Proof sequence

### P0 — Environment safety
- Confirm Docker is available.
- Create one disposable PostgreSQL container without a persistent volume.
- Bind its port to loopback only.
- Generate ephemeral passwords at runtime; never write them to tracked files.
- Verify server identity and empty database before provisioning.
- Refuse any configured target that is not the newly created proof instance.

### P1 — Principal and ownership provisioning
- Create the non-login owner role.
- Create the migrator login with only the ability to assume the owner role for migrations.
- Create separate Runtime and Governance logins.
- Create a fresh database owned by the non-login owner.
- Record effective role attributes and membership; verify no unintended superuser, CREATEDB, CREATEROLE, REPLICATION, BYPASSRLS, ownership, or role-assumption paths.

### P2 — Real Django schema
- Apply the project's current migrations to the disposable database using the migration identity and owner role.
- Do not use Runtime or Governance to apply migrations.
- Confirm migration completion and that the owner remains the owner of the relevant schema objects.

### P3 — Runtime negative proof
Using a fresh connection authenticated as `pinmarket_runtime`, verify:
- expected `current_user` and `session_user`;
- no owner/migrator/governance role assumption;
- no DDL, role administration, or database creation;
- no INSERT/UPDATE/DELETE on `catalog_catalogroleassignment`;
- ORM-equivalent INSERT and raw SQL INSERT are denied;
- UPDATE and DELETE are denied;
- setting `pinmarket.catalog_assignment_write='on'` and calling `set_config` does not change the denials;
- Runtime cannot execute any privileged governance routine or connect as Governance.

The test must verify both PostgreSQL error state and that the protected rows remain unchanged.

### P4 — Governance positive proof
Using a fresh connection authenticated as `pinmarket_catalog_governance`, verify only the narrowly granted operations required for assignment grant/revocation. Verify the existing constraints and triggers still reject:
- invalid roles;
- inactive assignment inserts or inserts with revocation metadata;
- assignment identity mutation;
- deletion;
- reactivation or repeated mutation after revocation.

This phase proves database privilege separation only. It does not claim that a production-ready authenticated command executor exists.

### P5 — Migration separation and cleanup
- Verify the migrator can apply a harmless migration rehearsal in the disposable database while Runtime cannot perform DDL.
- Capture a redacted privilege evidence report (role attributes, membership, database/schema/table/function privileges).
- Terminate connections and remove only the container/database created by this proof.
- Confirm cleanup and that no project database or persistent volume was touched.

## 5. Acceptance gates

The proof is **PASS** only if all are true:

1. The target database is demonstrably disposable and isolated.
2. The real project migrations complete under the migrator/owner boundary.
3. Runtime has no assignment INSERT, UPDATE, or DELETE privilege.
4. GUC spoofing cannot bypass the Runtime denials.
5. Runtime cannot assume or connect as owner, migrator, or Governance.
6. Governance can perform only the intended grant/revoke database writes.
7. Existing append-only/immutable constraints remain effective.
8. The migrator can perform DDL while Runtime cannot.
9. No secrets are committed or emitted in logs.
10. Cleanup removes the proof resources and leaves all other databases untouched.

Any unexpected grant, owner, membership, privilege, connection target, cleanup result, or trigger behavior is a **FAIL CLOSED**. Do not weaken the acceptance criteria to obtain a pass.

## 6. Explicit non-goals

This phase does not:
- change application runtime settings or defaults;
- change production/development database roles or grants;
- create or alter the user's existing database;
- implement the governance command-authentication protocol;
- introduce SECURITY DEFINER functions;
- change existing migrations or Catalog service behavior;
- apply migrations to any non-disposable database;
- merge or mark any pull request ready.

## 7. Next execution boundary

The disposable harness has since been executed successfully in GitHub Actions against an isolated PostgreSQL 18 container. A local laptop execution is optional and is not required to establish that CI run's result. The next required work is security review and reconciliation of the candidate signed-API trust boundary with the original separate-Governance design. No command will target the existing PinMarket database.


## 8. Supplemental finding — audit/outbox writer compatibility

A subsequent call-site audit confirmed that `record_catalog_event()` is used not only by authorization services but also by:
- `catalog/services/media.py` for adding/removing media usage;
- `catalog/services/publication.py` for publication-group creation and publication;
- `catalog/services/review.py` for review workflow transitions.

These writes currently occur synchronously inside the same domain transaction. Therefore, simply revoking Runtime INSERT on Audit/Outbox and granting those writes only to a separate worker would break legitimate domain operations or change their atomicity.

The candidate approaches and tradeoffs are recorded in `POSTGRES_AUDIT_AND_GOVERNANCE_WRITE_BOUNDARY_OPTIONS_v1.md`. A signed, narrowly scoped SECURITY DEFINER write API is the preferred *experiment*, not an accepted implementation.

The disposable proof must therefore add a separate verifier principal (non-login function owner/key reader) and test signed event/command envelopes, replay prevention, and atomic rollback. It must also verify that Runtime cannot read verifier keys, replace routines, or directly write protected tables. A bare Governance SQL login with direct table grants is not sufficient evidence of a safe end-to-end design.

Until the signed-envelope proof and compatibility tests pass, Phase B is **NOT COMPLETE**. No current service, model, migration, credential, or database grant is changed by this finding.


## 9. Disposable harness and CI execution

The following proof-only files are now present under `devtools/postgres_privilege_proof/`:

- `run.sh` — creates a loopback-only PostgreSQL 18 container using tmpfs, generates ephemeral credentials, applies migrations to the isolated database, runs the checks, and removes only its labeled container.
- `migrate.py` — verifies `session_user=pinmarket_migrator` and `current_user=pinmarket_owner` before applying migrations.
- `prepare_fixtures.py` — creates only synthetic users and one GLOBAL scope in the disposable database.
- `provision_verifier.sql` — installs the proof-only pgcrypto verifier, protected key/nonce tables, minimal verifier grants, and a narrowly scoped SECURITY DEFINER routine.
- `verify_orm.py` — proves Django ORM bulk_create and QuerySet.update are rejected by PostgreSQL under Runtime.
- `verify.py` — checks role attributes/membership, protected table grants, direct SQL denials, both GUC spoofing forms, function ownership/search_path, invalid/altered/expired/replayed signatures, signed domain event, signed grant/revoke, transaction rollback, and migration DDL separation.
- `README.md` — operator instructions and explicit scope limitations.

The harness is a **candidate-mechanism experiment**, not production application integration. In particular, the signing operation is simulated by the local proof runner; the current Django services do not yet sign envelopes or call this routine. The test therefore cannot establish end-to-end authorization until a later implementation design and integration test are approved.

GitHub Actions run #11 completed successfully on commit `ce3153e848f5f7ebea0050e1175e420c87b430b3`: https://github.com/reza-bagheri66/PM/actions/runs/44843984007. The job applied the real migrations through `pinmarket_migrator` -> `pinmarket_owner`, passed the implemented Runtime denial/GUC/signature/replay/atomicity checks, and removed its labeled disposable container. No local laptop execution is required for that CI evidence. If local reproduction is later desired, the command is:

```bash
bash devtools/postgres_privilege_proof/run.sh
```

It requires the project virtualenv, Docker Engine, and permission to run Docker. A non-zero exit is a failed proof and must be investigated, not bypassed. The harness does not alter the existing PinMarket database or local PostgreSQL roles.


## 10. CI result and deviations from the original topology

The successful CI run proves the candidate signed-envelope mechanism implemented by the harness, but it does **not** satisfy every acceptance statement in the original plan unchanged.

The actual harness provisions a non-login `pinmarket_verifier` function-owner/key-reader role, grants the Runtime login EXECUTE on the narrowly scoped signed routine, and requires `session_user = 'pinmarket_runtime'` inside that routine. The proof driver holds the ephemeral signing key and simulates the trusted signer while connecting as Runtime. It does not provision or exercise the originally proposed `pinmarket_catalog_governance` login.

Consequently:
- the original P3 assertion that Runtime cannot execute any privileged governance routine is not met by this Option A experiment; Runtime can execute the signed routine but cannot directly write the protected tables;
- the original P4 separate-Governance-login positive proof is not performed;
- the test demonstrates signature verification and database privilege isolation, not production signer isolation or domain-level authorization;
- the design documents must be reconciled before selecting the production trust boundary.

See `POSTGRES_RUNTIME_PRIVILEGE_PROOF_REVIEW_v1.md` for the evidence, findings F-01 through F-05, and required gates.

The CI result is therefore **candidate mechanism PASS**, while the broader Phase B architecture/acceptance gate remains **OPEN**. No production implementation is authorized by this result.


## 11. Architecture reconciliation after CI review

The candidate production direction is now documented in `POSTGRES_PRIVILEGED_WRITE_BOUNDARY_DECISION_v2.md`: narrowly scoped signed verifier APIs, with distinct contracts for domain audit/outbox append and Catalog role grant/revoke. Under the current SQL-compromise threat model, Runtime may EXECUTE only those fixed verifier APIs while retaining no direct protected-table DML. Full Django-process compromise remains outside this boundary.

The decision is conditional on application-side authorization before signing, exact canonical envelopes, signer/key isolation from SQL, replay and key lifecycle, and same-transaction integration. It does not authorize implementation.

The additional static review `POSTGRES_SIGNED_WRITE_HARNESS_SECURITY_REVIEW_v1.md` records concrete limitations of the current proof routine, including: no Catalog permission check inside SQL; no self-escalation check in the proof grant branch; broad domain-event labels without entity/revision existence validation; one GLOBAL-only fixture; no production canonicalization/constant-time proof; no key rotation; and proof-only broad SELECT grants. These are acceptance gaps, not failures of the assertions that passed in CI.

**Current disposition:** disposable mechanism CI = PASS; architecture direction = documented for review; application integration = NOT STARTED; production acceptance = OPEN.

## Reconciliation notice — proof topology aligned to decision v2 (2026-11-22)

This v1 plan remains historical evidence for the initial separate-Governance proposal and disposable harness. For the current synchronous transaction model, POSTGRES_PRIVILEGED_WRITE_BOUNDARY_DECISION_v2.md is authoritative.

**Corrected acceptance interpretation:**
- P3's historical requirement that Runtime cannot execute any privileged governance routine is superseded. Runtime must be able to EXECUTE only the fixed, operation-specific signed verifier APIs explicitly granted to it.
- P4's historical positive test using a separate pinmarket_catalog_governance LOGIN is not required by the selected Option A architecture.
- Runtime must still have no direct INSERT/UPDATE/DELETE on any of the six protected tables: catalog_catalogscope, catalog_catalogroleassignment, catalog_catalogauditevent, catalog_catalogoutboxevent, catalog_catalogpermission, and catalog_catalogrolepermission.
- Runtime must have no EXECUTE on internal SECURITY DEFINER helpers, parser functions, key/replay-ledger functions, or arbitrary mutation routines; no access to verifier keys/ledgers; no role assumption, DDL, owner privileges, or broad proof-only SELECT grants.
- The non-login verifier owner controls the fixed SECURITY DEFINER entry points. Runtime invokes only those fixed entry points with exact signed envelope bytes and detached signature.

The current threat model covers arbitrary SQL under the Runtime database identity, not full Django-process/host compromise. The trusted Django service performs request authentication, Actor binding, domain authorization, lock acquisition, and typed command construction before signing. The signature is not independent browser-session authentication. If full application-process compromise becomes in scope, this topology is insufficient without an independently authenticated signer service/identity assertion.

**Proof status remains qualified:** the disposable PostgreSQL Ed25519 proof covers synthetic verifier tables and synthetic Runtime credentials; the Catalog/Measurement Django regression covers real Django tests under the CI database setup. Neither proves the real application Runtime login, production signer custody, or integration against the actual Catalog schema.

No local or production database, role, grant, credential, migration, signer key, application code, merge, or deployment was changed by this reconciliation.