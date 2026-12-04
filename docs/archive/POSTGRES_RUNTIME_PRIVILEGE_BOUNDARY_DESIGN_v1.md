# PinMarket — PostgreSQL Runtime Privilege Boundary Design v1

**Status:** Technical design only — not implementation authorization  
**Branch:** `architecture/reconciliation-v3.2`  
**Date:** 2026-11-21  
**Scope:** PostgreSQL credentials, role separation, and privileged Catalog role-assignment writes.

## 1. Executive decision

PinMarket must not run its production Django web process as PostgreSQL's `postgres` superuser, as a database/schema owner, or as a role with `CREATEDB`, `CREATEROLE`, `BYPASSRLS`, or equivalent administrative privileges.

The web runtime must use a dedicated, non-owner, least-privilege database role. Schema ownership and DDL belong to a separate deployment/migration identity. Operations that the runtime must not perform directly—especially creation of `CatalogRoleAssignment` rows—must be mediated by a separately privileged execution boundary that is unavailable to the web runtime's database identity.

The existing transaction-local custom-GUC trigger marker remains useful as defense against accidental direct writes, but **is not a security boundary**. Any SQL caller authenticated as the same database role can set the custom GUC itself. A SECURITY DEFINER function does not solve this if the web runtime is granted EXECUTE on that function and can supply arbitrary actor/assignment parameters.

No production role, grant, schema, migration, credential, or data change is authorized by this document.

## 2. Current source findings

Verified on the architecture branch:

1. `FreshMarket/settings.py` defaults `DB_USER` to `postgres` and `DB_PASSWORD` to an empty string. These defaults are unsafe for production and are also copied into the README environment-variable table.
2. The README's development instructions create `pinmarket_user` with `CREATEDB` so Django can create test databases. That is a development/test convenience, not an acceptable production runtime privilege.
3. `catalog_assignment_write()` sets `pinmarket.catalog_assignment_write` with transaction-local `set_config(..., true)`.
4. Migration `0034_catalog_role_assignment_insert_guard` rejects inserts unless that marker equals `on`, and also checks that a new assignment is active and has no revocation metadata.
5. The marker is a caller-settable PostgreSQL custom GUC. A caller with the same SQL credentials can issue `SET LOCAL pinmarket.catalog_assignment_write = 'on'` or call `set_config`, then attempt the insert. Therefore the trigger protects against accidental ORM/raw/bulk writes that omit the application context, but it cannot distinguish the approved service from arbitrary SQL executed as the same role.
6. The application-side `ContextVar` and service authorization checks remain important for domain correctness, but neither changes PostgreSQL's authenticated role identity.

## 3. Threat model and security objective

### In scope

A SQL injection or other arbitrary-SQL execution path that obtains the credentials/connection identity used by the ordinary Django web runtime. The objective is to limit what that SQL caller can do even if it can issue arbitrary statements as that role.

### Not claimed

Role separation alone does not protect against full compromise of the deployment/migration identity, the privileged governance worker, the host, or all application processes. Those require separate operational controls, secret isolation, monitoring, and incident response.

### Security invariant

A SQL session authenticated as the ordinary web runtime role must not be able to create, alter, reactivate, or delete Catalog role assignments—not through direct SQL, ORM, bulk operations, custom GUC manipulation, or a callable privileged routine.

## 4. Target database principals

Use distinct PostgreSQL roles with explicit ownership and login characteristics. Names below are illustrative and must be reconciled with the actual deployment environment before provisioning.

| Principal | LOGIN | Purpose | Prohibited capabilities |
|---|---:|---|---|
| `pinmarket_owner` | No | Owns application schemas/tables/functions; used only as a non-login ownership role | No application connections |
| `pinmarket_migrator` | Yes, deployment-only | Applies reviewed Django migrations and controlled DDL; may `SET ROLE pinmarket_owner` only during deployment | Never configured in web, worker, shell, or public app environment |
| `pinmarket_runtime` | Yes | Ordinary Django web requests and routine domain writes | No superuser, database/schema ownership, DDL, role administration, CREATEDB, CREATEROLE, BYPASSRLS, or Catalog-role-assignment writes |
| `pinmarket_catalog_governance` | Yes, isolated process only | Executes the narrow privileged Catalog governance operation after independently validating the request | No superuser, general DDL, broad table ownership, or unrestricted write access |

The governance principal must not be available to the web process through a shared environment file or a database role that the web runtime can assume. Its credential belongs only to the separately deployed governance executor. The executor must have a narrow interface and its own audit/monitoring.

A test/developer database principal may have `CREATEDB` where Django's test database lifecycle requires it. That principal is never reused as a production runtime identity.

## 5. Privileged Catalog assignment boundary

### Required behavior

- Revoke INSERT, UPDATE, and DELETE on `catalog_catalogroleassignment` from `pinmarket_runtime`.
- Do not grant the web runtime EXECUTE on a privileged assignment function.
- Keep assignment identity immutable and revocation append-only as currently designed.
- Preserve domain authorization: the actor must hold the required permission in the exact scope; self-escalation, scope expansion, duplicate active assignments, and invalid lifecycle states must fail.
- Preserve transaction atomicity across assignment, audit event, and any required outbox event.
- Preserve database-enforced invariants. Python-only validation is not a substitute for database constraints.
- The governance executor must validate a narrowly defined command, actor, target user, role, exact scope, operation, reason, idempotency/correlation identifier, and current authorization state before requesting the privileged write.
- The privileged database operation should be exposed only to the governance principal. If implemented with SECURITY DEFINER, the function must be owned by a non-login owner role, use a fixed safe `search_path`, schema-qualify referenced objects, avoid dynamic SQL, revoke EXECUTE from PUBLIC, and grant EXECUTE only to the governance principal.
- Do not treat a caller-provided actor ID, ordinary custom GUC, request header, or untrusted queue row as proof of identity or authorization.
- The governance executor must authenticate the request independently of the SQL session. If a durable request/outbox is used, its authenticity and replay protection must be designed so that an arbitrary SQL caller using `pinmarket_runtime` cannot forge a privileged command merely by inserting a row. A signature/MAC key, if used, must not be stored in the database or exposed to the runtime SQL role; key custody and process-compromise assumptions must be explicit.
- The existing `pinmarket.catalog_assignment_write` marker may remain as an additional accidental-write guard, but it must not be the authorization mechanism and must not be described as a security boundary.

### Explicitly rejected shortcuts

1. **Keep runtime table INSERT and rely on the GUC trigger:** rejected; the caller can set the GUC.
2. **Add a secret token in another custom GUC:** rejected; a caller with the same SQL role can read/set session state and the database is not a safe secret store.
3. **Grant a SECURITY DEFINER function to the web runtime and pass `actor_id`:** rejected; arbitrary SQL can call the function with forged parameters unless the function has an independently authenticated authorization source.
4. **Make the web runtime a table owner or superuser and rely on Django services:** rejected; this defeats the database boundary.
5. **Use a broad worker database account for unrelated application writes:** rejected; privilege must be limited to the smallest operation set.

## 6. Configuration and deployment requirements

- Production startup must fail closed if the configured DB username is `postgres`, the password is empty, or the connection is using a known administrative/owner identity.
- Do not silently fall back to `postgres` or an empty password.
- Keep local development instructions explicit and separate from production configuration. A developer/test role may have `CREATEDB`; production runtime must not.
- Keep migration credentials out of web runtime configuration and rotate credentials independently.
- Provision PostgreSQL roles and grants through a reviewed deployment/DBA procedure, not an application migration that assumes superuser access.
- Restrict network reachability to PostgreSQL and use TLS where the deployment topology requires it.
- Log the effective database role and deployment identity at startup without logging passwords or connection secrets.

## 7. Required privilege verification

Before implementation is considered complete, verify the actual PostgreSQL grants—not just Django settings.

Using the real runtime login, prove all of the following:

- `current_user` is the intended runtime role and is not a superuser.
- It is not a database or schema owner and cannot `SET ROLE` to an owner, migrator, or governance role.
- It has no CREATEDB, CREATEROLE, REPLICATION, BYPASSRLS, or equivalent administrative attributes.
- It cannot create/alter/drop schemas, tables, triggers, functions, or roles.
- It cannot INSERT/UPDATE/DELETE Catalog role assignments.
- It cannot execute the privileged governance routine or connect as the governance executor.
- It cannot use custom GUC manipulation to bypass the denied table privileges.
- It retains only the SELECT/INSERT/UPDATE/DELETE privileges required by ordinary application paths.
- A separate migration login can apply reviewed migrations in a disposable database and is not present in runtime process configuration.
- The governance executor can perform only the intended assignment/revocation operations, and its audit/event writes commit atomically.

Record the results of `pg_roles`, `pg_auth_members`, `has_database_privilege`, `has_schema_privilege`, `has_table_privilege`, and relevant function EXECUTE checks. Redact secrets; retain the exact role names and privilege evidence.

## 8. PostgreSQL acceptance tests

Run against disposable PostgreSQL databases using the actual role identities, not only the developer's owner/superuser connection.

1. Runtime direct ORM `create()`, `bulk_create()`, raw INSERT, UPDATE, and DELETE on `CatalogRoleAssignment` are denied.
2. Runtime setting `pinmarket.catalog_assignment_write='on'` does not change those denials.
3. Runtime cannot call the privileged function or assume the governance role.
4. A normal authorized governance request succeeds through the isolated executor.
5. Unauthorized actor, out-of-scope target, inactive user, duplicate active grant, self-escalation, invalid role, malformed scope, forged request, and replayed request all fail closed.
6. Revocation preserves assignment history and cannot reactivate or rewrite the old assignment.
7. Assignment, audit, and outbox state roll back together on any failure.
8. A migration can be applied by the migration identity while the runtime identity remains unable to perform DDL.
9. A production-like settings test rejects `postgres`, empty DB password, and unsafe role attributes.

The tests must prove both the negative privilege boundary and the positive approved workflow.

## 9. Phased adoption

**Phase A — Evidence only (current):** source audit and this design. No DB role or grant changes.

**Phase B — Disposable proof:** provision the proposed roles in a disposable PostgreSQL instance; implement and test the narrow governance executor; prove runtime denials and migration success. Do not connect these roles to the main development database.

**Phase C — Deployment preparation:** document backup/restore, credential provisioning, rotation, monitoring, deployment ordering, rollback, and break-glass procedures. Review operational isolation of the governance executor.

**Phase D — Explicit implementation approval:** only after Phase B tests pass and the owner approves a separate implementation step may code/configuration/migration changes be prepared in an isolated PR.

**Phase E — Production rollout:** requires a separately approved deployment window, verified backup/restore, migration rehearsal, role/grant evidence, and rollback plan. This document grants no production authorization.

## 10. Current disposition

- Source finding: **CONFIRMED** — current settings default to PostgreSQL `postgres` with an empty password.
- GUC trigger: **DEFENSE IN DEPTH ONLY** — not a security boundary against arbitrary SQL using the same runtime identity.
- Production least-privilege role separation: **NOT IMPLEMENTED / NOT VERIFIED**.
- Isolated governance executor and authenticated command boundary: **DESIGN REQUIRED / NOT IMPLEMENTED**.
- Production startup fail-closed DB-role validation: **NOT IMPLEMENTED**.
- PostgreSQL tests using separate real role identities: **NOT RUN**.
- Main database, production database, schema, credentials, roles, grants, migrations, and application code: **UNCHANGED**.

This document is a technical proposal and acceptance contract only. It does not authorize schema changes, role provisioning, grants, migrations, production deployment, or merging any pull request.

## Reconciliation notice — authoritative boundary decision v2 (2026-11-22)

This v1 document is retained as historical source/review evidence. Its absolute prohibition on Runtime EXECUTE in §5 and its separate Governance-login topology are superseded for the current threat model by POSTGRES_PRIVILEGED_WRITE_BOUNDARY_DECISION_v2.md.

**Authoritative current direction:** Option A, fixed signed verifier APIs callable by the ordinary non-owner Runtime DB role. Runtime receives EXECUTE only on explicitly allowlisted, operation-specific verifier entry points; it receives no direct INSERT/UPDATE/DELETE on the six protected Catalog tables. It cannot read verifier public keys, mutate key/replay ledgers, invoke internal verifier helpers, alter routines/triggers, assume owner/verifier/migrator roles, or perform DDL.

A separate pinmarket_catalog_governance LOGIN is not part of this synchronous design. The non-login pinmarket_verifier owns SECURITY DEFINER routines and verifier-only key material. The Runtime EXECUTE exception is safe only under the signed-envelope and key-isolation requirements in decision v2; arbitrary actor IDs, GUCs, and unsigned commands remain untrusted.

**Threat-model boundary:** the current objective is arbitrary SQL execution using the ordinary Runtime database identity. Full Django-process/host compromise, signer compromise, deployment/migrator compromise, and PostgreSQL owner compromise are explicitly outside this claim. For this threat model, the signer may be an internal trusted Django service capability; a separate signer process is not mandatory. If full Django-process compromise is later included, the signer must move behind an independently authenticated process/service or equivalent hardware/secret boundary, and the Actor authentication protocol must be redesigned.

The signed Actor fields prove which Actor the trusted application signer authorized in the command; they do not independently prove browser-session identity to PostgreSQL. User authentication and request-to-Actor binding remain within the trusted Django application boundary. PostgreSQL independently rechecks current domain status/permissions and state; it cannot verify the browser session.

The v1 proof plan's P3 sentence that Runtime cannot execute any privileged routine is also superseded: Runtime can execute only the fixed signed verifier API. Its P4 separate-Governance-login proof is historical and is not required for this selected synchronous design. The disposable Ed25519 proof demonstrates the candidate mechanism only, not actual Django integration or production acceptance.

No application, migration, database, role, grant, credential, key, deployment, merge, or PR-readiness change is authorized by this reconciliation notice.