# Disposable PostgreSQL Runtime Privilege Proof

This is a **local, disposable security experiment**, not an application deployment and not a production migration.

## Safety properties

`run.sh`:

- creates one uniquely named PostgreSQL 18 container;
- binds its random host port to `127.0.0.1` only;
- stores the database files in container tmpfs (no persistent Docker volume);
- creates a fresh database named `pinmarket_proof` inside that container;
- creates synthetic users and a synthetic GLOBAL Catalog scope only;
- applies the real Django migrations only to that new database;
- generates temporary passwords and an HMAC key at runtime;
- never writes credentials to the repository or the user's `.env`;
- removes only the container carrying its unique proof label when the script exits.

It does not connect to the existing PinMarket database, use its credentials, alter local PostgreSQL roles, change any existing database, or edit application settings/migrations.

## Prerequisites

1. Run from the PinMarket checkout on the Ubuntu laptop.
2. Activate the project's existing virtual environment so the selected Python has Django and `psycopg` installed.
3. Docker Engine must be running and the current user must be able to run `docker`.
4. The first run may need to pull `postgres:18-alpine`.

## Run

From the repository root:

```bash
bash devtools/postgres_privilege_proof/run.sh
```

The script performs safety checks before creating anything. If a check or proof assertion fails, it exits non-zero and removes its own disposable container. Do not remove or weaken a failing assertion just to obtain a passing result; preserve the failure output for review.

## Read-only schema inventory

The CI harness also executes `inspect_actual_schema.sql` against the fully migrated disposable schema:
- as the actual `pinmarket_runtime` login;
- as the actual `pinmarket_migrator` login;
- with `SET ROLE pinmarket_owner` and `SET ROLE pinmarket_verifier` from the disposable superuser session, because those two roles are intentionally `NOLOGIN`.

The inventory is read-only and records session/effective identities, database/schema/table/sequence/function privileges, ownership, memberships, ACL entries, constraints, foreign keys, indexes, and triggers. This validates the inventory SQL against PostgreSQL 18 and the project's real migration set. It is still a disposable proof: it does not reveal or establish grants in any existing development or production database.

## What the proof covers

- Real project migrations execute with `session_user=pinmarket_migrator` and `current_user=pinmarket_owner`.
- Runtime is a non-admin login and cannot assume owner, migrator, or verifier roles.
- Runtime has SELECT-only access and direct INSERT/UPDATE/DELETE is denied on all six protected governance tables: Scope, RoleAssignment, AuditEvent, OutboxEvent, Permission, and RolePermission. Django ORM `bulk_create`/QuerySet updates and raw SQL denial checks cover Assignment, Audit, and Outbox, including attempts to bypass the legacy GUC.
- Runtime cannot read the verifier key or alter protected tables/routines.
- A narrowly scoped SECURITY DEFINER routine verifies a signed envelope, consumes a one-time command ID, and performs grant/revoke or domain-event writes.
- Forged, altered, expired, and replayed envelopes are rejected.
- Assignment, Audit, and Outbox writes roll back together.
- A migrator can perform DDL while Runtime cannot.

## Important limitations

A passing result proves only the disposable PostgreSQL privilege mechanism and the candidate signed-envelope protocol. It does **not** prove that the current Django application has been integrated with that protocol, that every existing domain workflow still works under the eventual complete Runtime grants, or that the application signing key is protected against full process compromise.

The test routine is disposable proof code. It must not be copied into production as-is. Production design still needs an explicit authorization/signing contract, canonical envelope versioning, key custody and rotation, replay retention, domain-level authorization integration, event/outbox compatibility, bootstrap/break-glass handling, deployment provisioning, and independent review.

No pull request is merged or marked ready by this proof.
