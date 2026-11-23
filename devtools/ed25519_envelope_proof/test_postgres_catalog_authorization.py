"""Runtime-side end-to-end PostgreSQL signed Catalog role mutation proof."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
import os
import threading
import psycopg


def payload(name: str) -> tuple[bytes, bytes]:
    return (bytes.fromhex(os.environ[f"{name}_ENVELOPE_HEX"]),
            bytes.fromhex(os.environ[f"{name}_SIGNATURE_HEX"]))


def consume(conn, name: str):
    envelope, signature = payload(name)
    return conn.execute(
        "SELECT * FROM proof_envelope_v1.consume_signed_command(%s, %s)",
        (envelope, signature),
    ).fetchone()


def consume_duplicate_role_command(name: str):
    envelope, signature = payload(name)
    barrier = threading.Barrier(2)

    def worker():
        with psycopg.connect(
            host=os.environ["PGHOST"], port=os.environ["PGPORT"],
            dbname=os.environ["PGDATABASE"], user=os.environ["PGUSER"],
            password=os.environ["PGPASSWORD"], autocommit=False,
        ) as connection:
            barrier.wait(timeout=10)
            try:
                row = connection.execute(
                    "SELECT * FROM proof_envelope_v1.consume_signed_command(%s, %s)",
                    (envelope, signature),
                ).fetchone()
                connection.commit()
                return row
            except Exception:
                connection.rollback()
                raise

    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = [future.result(timeout=30) for future in
                (pool.submit(worker), pool.submit(worker))]
    if any(row is None for row in rows):
        raise AssertionError(f"concurrent signed role command returned no result: {rows}")
    if sorted(bool(row[2]) for row in rows) != [False, True]:
        raise AssertionError(f"expected one role mutation and one replay: {rows}")
    if rows[0][:2] != rows[1][:2]:
        raise AssertionError(f"concurrent role retries returned different outcomes: {rows}")
    return rows


with psycopg.connect(
    host=os.environ["PGHOST"], port=os.environ["PGPORT"],
    dbname=os.environ["PGDATABASE"], user=os.environ["PGUSER"],
    password=os.environ["PGPASSWORD"], autocommit=True,
) as conn:
    if os.environ.get("EXPECT_PERMISSION_REVOKED") == "1":
        try:
            consume(conn, "AUTH_PERMISSION_REVOKED")
        except Exception:
            print("PASS: a newly signed grant was rejected after DB permission authority was revoked.")
        else:
            raise AssertionError("stale signed authority was accepted after RolePermission changed")
        raise SystemExit(0)

    successful = {}
    for name in ("AUTH_VALID_GRANT", "AUTH_EXACT_ENTITY_GRANT",
                 "AUTH_GLOBAL_FALLBACK_GRANT"):
        row = consume(conn, name)
        if row is None or row[2] is not False:
            raise AssertionError(f"{name} did not execute as first-use: {row}")
        successful[name] = row

    retry = consume(conn, "AUTH_VALID_GRANT")
    first = successful["AUTH_VALID_GRANT"]
    if retry is None or retry[2] is not True or retry[:2] != first[:2]:
        raise AssertionError(f"exact retry changed durable result: {retry}")

    concurrent = consume_duplicate_role_command("AUTH_CONCURRENT_GRANT")
    print("PASS: two independent PostgreSQL sessions produced one signed role grant and one exact replay.")

    for name in ("AUTH_WRONG_AUTHORITY", "AUTH_INACTIVE_ACTOR", "AUTH_INACTIVE_TARGET",
                 "AUTH_SELF_GRANT", "AUTH_NO_AUTHORITY", "AUTH_EXPANSION_GRANT",
                 "AUTH_DUPLICATE_GRANT", "AUTH_SCOPE_MISMATCH", "AUTH_WRONG_TARGET_TYPE",
                 "AUTH_WRONG_OPERATION", "AUTH_UNKNOWN_ROLE_CODE", "AUTH_REVOKE_MISMATCH",
                 "AUTH_LAST_ADMIN_REVOKE"):
        try:
            consume(conn, name)
        except Exception:
            continue
        raise AssertionError(f"{name} was unexpectedly accepted")

    # Revoke only after duplicate-grant rejection observed the active fixture.
    revoked = consume(conn, "AUTH_VALID_REVOKE")
    if revoked is None or revoked[2] is not False:
        raise AssertionError(f"AUTH_VALID_REVOKE did not execute as first-use: {revoked}")

    for name in ("AUTH_FAIL_AFTER_MUTATION", "AUTH_FAIL_AFTER_AUDIT", "AUTH_FAIL_AFTER_OUTBOX"):
        try:
            consume(conn, name)
        except Exception:
            continue
        raise AssertionError(f"{name} failure injection unexpectedly committed")

    protected = ("proof_envelope_v1.proof_catalog_users",
        "proof_envelope_v1.proof_catalog_scopes",
        "proof_envelope_v1.proof_catalog_role_permissions",
        "proof_envelope_v1.proof_catalog_assignments",
        "proof_envelope_v1.command_ledger", "proof_envelope_v1.nonce_ledger",
        "proof_envelope_v1.command_outcomes",
        "proof_envelope_v1.proof_catalog_audit_events",
        "proof_envelope_v1.proof_catalog_outbox_events")
    for table in protected:
        if conn.execute("SELECT has_table_privilege(current_user,%s,'SELECT')",
                        (table,)).fetchone()[0]:
            raise AssertionError(f"Runtime can read protected table {table}")

    for fn in ("proof_envelope_v1.validate_signed_role_command(bytea,bytea)",
               "proof_envelope_v1.apply_signed_role_command(bytea,bytea,uuid,bytea)",
               "proof_envelope_v1.verify_and_parse(bytea,bytea)"):
        if conn.execute("SELECT has_function_privilege(current_user,%s,'EXECUTE')",
                        (fn,)).fetchone()[0]:
            raise AssertionError(f"Runtime can directly execute helper {fn}")
    if not conn.execute(
        "SELECT has_function_privilege(current_user,"
        "'proof_envelope_v1.consume_signed_command(bytea,bytea)','EXECUTE')"
    ).fetchone()[0]:
        raise AssertionError("Runtime cannot execute fixed consume API")
    print("PASS: signed role mutation, authorization, idempotency, Audit/Outbox, rollback, and Runtime isolation.")
