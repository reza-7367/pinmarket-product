"""Exercise the real migrated tables and signed-write boundary in a disposable PostgreSQL DB."""
import hashlib
import hmac
import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg

HOST = os.environ["DB_HOST"]
PORT = int(os.environ["DB_PORT"])
DB = os.environ["DB_NAME"]
SIGNING_KEY = bytes.fromhex(os.environ["PROOF_SIGNING_KEY_HEX"])
STATE = json.loads(Path(os.environ["PROOF_STATE_FILE"]).read_text(encoding="utf-8"))


def connect(user, password):
    return psycopg.connect(
        host=HOST, port=PORT, dbname=DB, user=user, password=password,
        connect_timeout=5, application_name="pinmarket-disposable-privilege-proof",
    )


def pass_step(message):
    print(f"PASS: {message}")


def expect_error(label, operation, sqlstate=None):
    try:
        operation()
    except psycopg.Error as exc:
        if sqlstate and exc.sqlstate != sqlstate:
            raise AssertionError(f"{label}: expected SQLSTATE {sqlstate}, got {exc.sqlstate}: {exc}")
        pass_step(f"{label} (SQLSTATE {exc.sqlstate})")
    else:
        raise AssertionError(f"FAIL: {label} unexpectedly succeeded")


def denied_statement(conn, sql, params=None, label="Runtime write denied"):
    def operation():
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(sql, params)
    expect_error(label, operation, "42501")


def make_envelope(operation, **fields):
    now = datetime.now(timezone.utc)
    doc = {
        "schema_version": "1",
        "operation": operation,
        "command_id": str(uuid.uuid4()),
        "expires_at": (now + timedelta(minutes=2)).isoformat(),
        "actor_id": STATE["actor_id"],
        "event_id": str(uuid.uuid4()),
        "correlation_id": str(uuid.uuid4()),
        "reason": "Disposable PostgreSQL privilege proof",
    }
    doc.update(fields)
    payload = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    signature = hmac.new(SIGNING_KEY, payload.encode("utf-8"), hashlib.sha256).digest()
    return doc, payload, signature


def call_signed(conn, envelope):
    _, payload, signature = envelope
    with conn.cursor() as cur:
        cur.execute(
            "SELECT public.pinmarket_apply_signed_catalog_write(%s, %s, %s)",
            ["proof-v1", payload, signature],
        )
        return cur.fetchone()[0]


def count_rows(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM public.catalog_catalogroleassignment")
        assignments = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM public.catalog_catalogauditevent")
        audits = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM public.catalog_catalogoutboxevent")
        outbox = cur.fetchone()[0]
    return assignments, audits, outbox


runtime_password = os.environ["PROOF_RUNTIME_PASSWORD"]
migrator_password = os.environ["PROOF_MIGRATOR_PASSWORD"]

with connect("pinmarket_runtime", runtime_password) as runtime:
    with runtime.cursor() as cur:
        cur.execute("SELECT session_user, current_user, current_database()")
        identity = cur.fetchone()
    if identity != ("pinmarket_runtime", "pinmarket_runtime", "pinmarket_proof"):
        raise AssertionError(f"Runtime identity mismatch: {identity!r}")

    with runtime.cursor() as cur:
        cur.execute("""
            SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolreplication,
                   rolbypassrls, rolcanlogin
            FROM pg_roles
            WHERE rolname IN ('pinmarket_owner', 'pinmarket_migrator',
                              'pinmarket_runtime', 'pinmarket_verifier')
            ORDER BY rolname
        """)
        role_rows = {row[0]: row[1:] for row in cur.fetchall()}
    expected_names = {"pinmarket_owner", "pinmarket_migrator", "pinmarket_runtime", "pinmarket_verifier"}
    if set(role_rows) != expected_names:
        raise AssertionError(f"Unexpected role inventory: {set(role_rows)!r}")
    for role, (superuser, createdb, createrole, replication, bypassrls, canlogin) in role_rows.items():
        if any((superuser, createdb, createrole, replication, bypassrls)):
            raise AssertionError(f"Administrative attributes found on {role}: {role_rows[role]!r}")
    if role_rows["pinmarket_owner"][-1] or role_rows["pinmarket_verifier"][-1]:
        raise AssertionError("Owner and verifier roles must be NOLOGIN")
    pass_step("role inventory has no administrative attributes; owner/verifier are NOLOGIN")

    with runtime.cursor() as cur:
        cur.execute("""
            SELECT pg_has_role('pinmarket_runtime', 'pinmarket_owner', 'SET'),
                   pg_has_role('pinmarket_runtime', 'pinmarket_migrator', 'SET'),
                   pg_has_role('pinmarket_runtime', 'pinmarket_verifier', 'SET'),
                   has_schema_privilege('pinmarket_runtime', 'public', 'CREATE'),
                   has_schema_privilege('pinmarket_runtime', 'proof_private', 'USAGE'),
                   has_function_privilege('pinmarket_runtime',
                     'public.pinmarket_apply_signed_catalog_write(text,text,bytea)', 'EXECUTE')
        """)
        owner_set, migrator_set, verifier_set, schema_create, private_usage, function_execute = cur.fetchone()
    if any((owner_set, migrator_set, verifier_set, schema_create, private_usage)) or not function_execute:
        raise AssertionError("Runtime role membership/schema/function privilege boundary is incorrect")
    pass_step("Runtime cannot assume privileged roles, create in public, or read verifier schema; only signed routine is executable")

    with runtime.cursor() as cur:
        cur.execute("""
            SELECT has_table_privilege('pinmarket_runtime', 'public.catalog_catalogroleassignment', 'SELECT'),
                   has_table_privilege('pinmarket_runtime', 'public.catalog_catalogroleassignment', 'INSERT'),
                   has_table_privilege('pinmarket_runtime', 'public.catalog_catalogroleassignment', 'UPDATE'),
                   has_table_privilege('pinmarket_runtime', 'public.catalog_catalogroleassignment', 'DELETE'),
                   has_table_privilege('pinmarket_runtime', 'public.catalog_catalogauditevent', 'INSERT'),
                   has_table_privilege('pinmarket_runtime', 'public.catalog_catalogauditevent', 'UPDATE'),
                   has_table_privilege('pinmarket_runtime', 'public.catalog_catalogauditevent', 'DELETE'),
                   has_table_privilege('pinmarket_runtime', 'public.catalog_catalogoutboxevent', 'INSERT'),
                   has_table_privilege('pinmarket_runtime', 'public.catalog_catalogoutboxevent', 'UPDATE'),
                   has_table_privilege('pinmarket_runtime', 'public.catalog_catalogoutboxevent', 'DELETE'),
                   has_table_privilege(
                       'pinmarket_verifier',
                       (SELECT c.oid FROM pg_class c
                        JOIN pg_namespace n ON n.oid = c.relnamespace
                        WHERE n.nspname = 'proof_private' AND c.relname = 'signing_keys'),
                       'SELECT')
        """)
        privileges = cur.fetchone()
    if privileges != (True, False, False, False, False, False, False, False, False, False, True):
        raise AssertionError(f"Unexpected protected-table privileges: {privileges!r}")
    pass_step("Runtime has read-only protected-table access; verifier alone can read signing key")
    # The architecture decision protects six tables, not only the three used by the original signed-write harness.
    protected_tables = (
        "catalog_catalogscope",
        "catalog_catalogroleassignment",
        "catalog_catalogauditevent",
        "catalog_catalogoutboxevent",
        "catalog_catalogpermission",
        "catalog_catalogrolepermission",
    )
    for table in protected_tables:
        with runtime.cursor() as cur:
            cur.execute(
                "SELECT has_table_privilege(%s, 'SELECT'), "
                "has_table_privilege(%s, 'INSERT'), "
                "has_table_privilege(%s, 'UPDATE'), "
                "has_table_privilege(%s, 'DELETE')",
                (f"public.{table}", f"public.{table}", f"public.{table}", f"public.{table}"),
            )
            table_privileges = cur.fetchone()
        if table_privileges != (True, False, False, False):
            raise AssertionError(f"Unexpected Runtime privileges on protected table {table}: {table_privileges!r}")
    pass_step("Runtime has SELECT-only access on all six protected governance tables")

    # SELECT-only is not a deployable Runtime grant while Django relies on
    # select_for_update(): PostgreSQL also requires UPDATE privilege on at
    # least one column of each relation locked by FOR UPDATE.
    for table in (
        "catalog_category",
        "catalog_product",
        "catalog_catalogscope",
        "catalog_catalogreviewrequest",
        "measurement_measurementunit",
        "measurement_measurementunitrevision",
    ):
        denied_statement(
            runtime,
            f"SELECT id FROM public.{table} WHERE FALSE FOR UPDATE",
            label=f"Runtime SELECT FOR UPDATE denied on {table} (read-only candidate)",
        )
    pass_step(
        "read-only Runtime cannot execute current Django row-lock paths; "
        "this candidate grant model is not a deployable Runtime design"
    )


    with runtime.cursor() as cur:
        cur.execute("""
            SELECT has_table_privilege('pinmarket_verifier', 'public.catalog_catalogauditevent', 'SELECT'),
                   has_table_privilege('pinmarket_verifier', 'public.catalog_catalogauditevent', 'INSERT'),
                   has_table_privilege('pinmarket_verifier', 'public.catalog_catalogauditevent', 'UPDATE'),
                   has_table_privilege('pinmarket_verifier', 'public.catalog_catalogauditevent', 'DELETE'),
                   has_table_privilege('pinmarket_verifier', 'public.catalog_catalogoutboxevent', 'SELECT'),
                   has_table_privilege('pinmarket_verifier', 'public.catalog_catalogoutboxevent', 'INSERT'),
                   has_table_privilege('pinmarket_verifier', 'public.catalog_catalogoutboxevent', 'UPDATE'),
                   has_table_privilege('pinmarket_verifier', 'public.catalog_catalogoutboxevent', 'DELETE')
        """)
        verifier_event_privileges = cur.fetchone()
    if verifier_event_privileges != (True, True, False, False, True, True, False, False):
        raise AssertionError(f"Verifier Audit/Outbox grants are not minimal: {verifier_event_privileges!r}")
    pass_step("Verifier has only SELECT/INSERT on Audit/Outbox; no UPDATE/DELETE")

    with runtime.cursor() as cur:
        cur.execute("""
            SELECT owner.rolname, p.prosecdef, p.proconfig
            FROM pg_proc p
            JOIN pg_namespace n ON n.oid = p.pronamespace
            JOIN pg_roles owner ON owner.oid = p.proowner
            WHERE n.nspname = 'public'
              AND p.proname = 'pinmarket_apply_signed_catalog_write'
        """)
        function_owner, is_security_definer, function_config = cur.fetchone()
    if function_owner != "pinmarket_verifier" or not is_security_definer:
        raise AssertionError("Signed routine is not owned by the non-login verifier SECURITY DEFINER role")
    if not function_config or not any(
        item.startswith("search_path=pg_catalog, public, proof_private")
        for item in function_config
    ):
        raise AssertionError(f"Signed routine lacks the fixed safe search_path: {function_config!r}")
    with runtime.cursor() as cur:
        cur.execute("""
            SELECT table_owner.rolname
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            JOIN pg_roles table_owner ON table_owner.oid = c.relowner
            WHERE n.nspname = 'public'
              AND c.relname = 'catalog_catalogroleassignment'
        """)
        assignment_table_owner = cur.fetchone()[0]
    if assignment_table_owner != "pinmarket_owner" or assignment_table_owner == function_owner:
        raise AssertionError("Verifier must not own the protected assignment table")
    pass_step("signed routine is verifier-owned SECURITY DEFINER with fixed safe search_path; table remains owner-owned")

    # Trigger-sensitive domain state is also outside the direct Runtime write boundary.
    for table in ("catalog_productcategoryassignment", "catalog_gtincurrentassignment"):
        denied_statement(
            runtime,
            f"INSERT INTO public.{table} DEFAULT VALUES",
            label=f"Runtime direct INSERT denied on trigger-sensitive table {table}",
        )
        denied_statement(
            runtime,
            f"UPDATE public.{table} SET id = id WHERE FALSE",
            label=f"Runtime direct UPDATE denied on trigger-sensitive table {table}",
        )
        denied_statement(
            runtime,
            f"DELETE FROM public.{table} WHERE FALSE",
            label=f"Runtime direct DELETE denied on trigger-sensitive table {table}",
        )

    denied_statement(runtime,
        "INSERT INTO public.catalog_catalogroleassignment "
        "(user_id, role, scope_id, is_active, created_at, created_by_id, revoked_at, revoked_by_id) "
        "VALUES (%s, 'CATALOG_EDITOR', %s, TRUE, clock_timestamp(), %s, NULL, NULL)",
        [STATE["target_user_id"], STATE["scope_id"], STATE["actor_id"]],
        "Runtime direct assignment INSERT denied")
    denied_statement(runtime,
        "UPDATE public.catalog_catalogroleassignment SET is_active = FALSE WHERE id = -1",
        label="Runtime direct assignment UPDATE denied")
    denied_statement(runtime,
        "DELETE FROM public.catalog_catalogroleassignment WHERE id = -1",
        label="Runtime direct assignment DELETE denied")
    # Direct DML against the remaining three protected governance tables must fail before constraints/triggers.
    for table in ("catalog_catalogscope", "catalog_catalogpermission", "catalog_catalogrolepermission"):
        denied_statement(runtime,
            f"INSERT INTO public.{table} DEFAULT VALUES",
            label=f"Runtime direct INSERT denied on {table}")
        denied_statement(runtime,
            f"UPDATE public.{table} SET id = id WHERE FALSE",
            label=f"Runtime direct UPDATE denied on {table}")
        denied_statement(runtime,
            f"DELETE FROM public.{table} WHERE FALSE",
            label=f"Runtime direct DELETE denied on {table}")

    denied_statement(runtime,
        "INSERT INTO public.catalog_catalogauditevent DEFAULT VALUES",
        label="Runtime direct Audit INSERT denied")
    denied_statement(runtime,
        "INSERT INTO public.catalog_catalogoutboxevent DEFAULT VALUES",
        label="Runtime direct Outbox INSERT denied")
    denied_statement(runtime,
        "UPDATE public.catalog_catalogauditevent SET reason = 'forged' WHERE id = -1",
        label="Runtime direct Audit UPDATE denied")
    denied_statement(runtime,
        "DELETE FROM public.catalog_catalogauditevent WHERE id = -1",
        label="Runtime direct Audit DELETE denied")
    denied_statement(runtime,
        "UPDATE public.catalog_catalogoutboxevent SET status = 'DEAD' WHERE id = -1",
        label="Runtime direct Outbox UPDATE denied")
    denied_statement(runtime,
        "DELETE FROM public.catalog_catalogoutboxevent WHERE id = -1",
        label="Runtime direct Outbox DELETE denied")
    denied_statement(runtime,
        "CREATE OR REPLACE FUNCTION public.pinmarket_apply_signed_catalog_write(text, text, bytea) "
        "RETURNS jsonb LANGUAGE sql AS 'SELECT NULL::jsonb'",
        label="Runtime cannot replace the verifier routine")
    denied_statement(runtime,
        "CREATE TABLE public.pinmarket_runtime_must_not_create(id integer)",
        label="Runtime DDL denied")
    denied_statement(runtime,
        "SET ROLE pinmarket_owner",
        label="Runtime cannot SET ROLE owner")
    denied_statement(runtime,
        "SELECT * FROM proof_private.signing_keys",
        label="Runtime cannot read verifier key")

    # Prove that setting the old caller-controlled GUC cannot restore direct INSERT.
    def guc_bypass_attempt():
        with runtime.transaction():
            with runtime.cursor() as cur:
                cur.execute("SELECT set_config('pinmarket.catalog_assignment_write', 'on', true)")
                cur.execute(
                    "INSERT INTO public.catalog_catalogroleassignment "
                    "(user_id, role, scope_id, is_active, created_at, created_by_id, revoked_at, revoked_by_id) "
                    "VALUES (%s, 'CATALOG_EDITOR', %s, TRUE, clock_timestamp(), %s, NULL, NULL)",
                    [STATE["target_user_id"], STATE["scope_id"], STATE["actor_id"]],
                )
    expect_error("Runtime set_config GUC spoofing cannot bypass table privilege denial", guc_bypass_attempt, "42501")

    def set_local_bypass_attempt():
        with runtime.transaction():
            with runtime.cursor() as cur:
                cur.execute("SET LOCAL pinmarket.catalog_assignment_write = 'on'")
                cur.execute(
                    "INSERT INTO public.catalog_catalogroleassignment "
                    "(user_id, role, scope_id, is_active, created_at, created_by_id, revoked_at, revoked_by_id) "
                    "VALUES (%s, 'CATALOG_EDITOR', %s, TRUE, clock_timestamp(), %s, NULL, NULL)",
                    [STATE["target_user_id"], STATE["scope_id"], STATE["actor_id"]],
                )
    expect_error("Runtime SET LOCAL GUC spoofing cannot bypass table privilege denial", set_local_bypass_attempt, "42501")

    # A signed routine is callable, but forged/altered/expired envelopes are not.
    forged = make_envelope("GRANT_ROLE", target_user_id=STATE["target_user_id"],
                           role="CATALOG_EDITOR", scope_id=STATE["scope_id"])
    def invalid_signature():
        with runtime.transaction():
            with runtime.cursor() as cur:
                cur.execute(
                    "SELECT public.pinmarket_apply_signed_catalog_write(%s, %s, %s)",
                    ["proof-v1", forged[1], b"\\x00" * 32],
                )
    expect_error("Forged signature rejected", invalid_signature, "42501")

    altered_doc = dict(forged[0])
    altered_doc["actor_id"] = STATE["target_user_id"]
    altered_payload = json.dumps(altered_doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    def altered_payload_attempt():
        with runtime.transaction():
            with runtime.cursor() as cur:
                cur.execute(
                    "SELECT public.pinmarket_apply_signed_catalog_write(%s, %s, %s)",
                    ["proof-v1", altered_payload, forged[2]],
                )
    expect_error("Changing signed actor/payload without a new signature is rejected", altered_payload_attempt, "42501")

    expired_doc, expired_payload, expired_sig = make_envelope(
        "GRANT_ROLE", target_user_id=STATE["target_user_id"],
        role="CATALOG_EDITOR", scope_id=STATE["scope_id"],
        expires_at=(datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),
    )
    def expired_attempt():
        with runtime.transaction():
            with runtime.cursor() as cur:
                cur.execute(
                    "SELECT public.pinmarket_apply_signed_catalog_write(%s, %s, %s)",
                    ["proof-v1", expired_payload, expired_sig],
                )
    expect_error("Expired signed command rejected", expired_attempt, "22023")

    invalid_role_doc = make_envelope(
        "GRANT_ROLE", target_user_id=STATE["target_user_id"],
        role="SUPERUSER", scope_id=STATE["scope_id"],
    )
    def invalid_role_attempt():
        with runtime.transaction():
            call_signed(runtime, invalid_role_doc)
    expect_error("Signed command with an unsupported role rejected", invalid_role_attempt, "22023")

with connect("pinmarket_migrator", migrator_password) as migrator:
    with migrator.transaction():
        with migrator.cursor() as cur:
            cur.execute("SET ROLE pinmarket_owner")
            cur.execute("SELECT session_user, current_user")
            if cur.fetchone() != ("pinmarket_migrator", "pinmarket_owner"):
                raise AssertionError("Migrator could not assume the owner role as intended")
            cur.execute("CREATE TABLE public.pinmarket_migrator_ddl_probe(id integer)")
            cur.execute("DROP TABLE public.pinmarket_migrator_ddl_probe")
pass_step("Migrator can assume owner and perform DDL; Runtime cannot")

with connect("pinmarket_runtime", runtime_password) as runtime:
    before = count_rows(runtime)
    grant_doc = make_envelope(
        "GRANT_ROLE", target_user_id=STATE["target_user_id"],
        role="CATALOG_EDITOR", scope_id=STATE["scope_id"],
    )
    class RollbackProbe(Exception):
        pass
    try:
        with runtime.transaction():
            call_signed(runtime, grant_doc)
            raise RollbackProbe()
    except RollbackProbe:
        pass
    if count_rows(runtime) != before:
        raise AssertionError("Signed grant did not roll back assignment/audit/outbox atomically")
    pass_step("signed grant + audit + outbox roll back atomically")

    grant_result = call_signed(runtime, grant_doc)
    assignment_id = grant_result["assignment_id"]
    if not assignment_id:
        raise AssertionError(f"Signed grant returned no assignment id: {grant_result!r}")
    pass_step("valid signed grant creates assignment, audit, and outbox")

    def replay_grant():
        with runtime.transaction():
            call_signed(runtime, grant_doc)
    expect_error("Replayed command ID rejected", replay_grant, "23505")

    domain_doc = make_envelope(
        "DOMAIN_EVENT", action="PROOF_DOMAIN_EVENT",
        event_type="catalog.proof.domain_event.v1",
        entity_type="catalog.catalogscope", entity_id=STATE["scope_id"],
        data={"proof": True}, reason="Signed domain event proof",
    )
    domain_result = call_signed(runtime, domain_doc)
    if domain_result["operation"] != "DOMAIN_EVENT":
        raise AssertionError(f"Unexpected domain event result: {domain_result!r}")
    pass_step("valid signed domain event creates immutable Audit and Outbox records")

    revoke_doc = make_envelope(
        "REVOKE_ROLE", target_user_id=STATE["target_user_id"],
        role="CATALOG_EDITOR", scope_id=STATE["scope_id"],
        assignment_id=assignment_id,
    )
    revoke_result = call_signed(runtime, revoke_doc)
    if revoke_result["assignment_id"] != assignment_id:
        raise AssertionError(f"Signed revoke returned wrong assignment: {revoke_result!r}")
    with runtime.cursor() as cur:
        cur.execute(
            "SELECT is_active, revoked_at, revoked_by_id "
            "FROM public.catalog_catalogroleassignment WHERE id = %s", [assignment_id]
        )
        state = cur.fetchone()
    if state is None or state[0] is not False or state[1] is None or state[2] != STATE["actor_id"]:
        raise AssertionError(f"Revocation state is invalid: {state!r}")
    pass_step("valid signed revocation preserves history and writes audit/outbox")

    def reactivate_attempt():
        with runtime.transaction():
            call_signed(runtime, make_envelope(
                "REVOKE_ROLE", target_user_id=STATE["target_user_id"],
                role="CATALOG_EDITOR", scope_id=STATE["scope_id"],
                assignment_id=assignment_id,
            ))
    expect_error("Already-revoked assignment cannot be revoked/reactivated again", reactivate_attempt)

    with runtime.cursor() as cur:
        cur.execute("SELECT count(*) FROM public.catalog_catalogauditevent")
        audit_count = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM public.catalog_catalogoutboxevent")
        outbox_count = cur.fetchone()[0]
    if audit_count != 3 or outbox_count != 3:
        raise AssertionError(f"Expected exactly three audit/outbox pairs; got {audit_count}/{outbox_count}")
    pass_step("grant, domain event, and revoke each produced exactly one Audit/Outbox pair")

print("RESULT: PASS — disposable PostgreSQL privilege-boundary proof completed.")
