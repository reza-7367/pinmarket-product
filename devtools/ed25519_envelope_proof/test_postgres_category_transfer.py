"""Runtime-side signed Product Category transfer proof for disposable PostgreSQL."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sys
import threading

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from devtools.ed25519_envelope_proof.codec import decode


def vector(name: str) -> tuple[bytes, bytes]:
    return (
        bytes.fromhex(os.environ[f"{name}_ENVELOPE_HEX"]),
        bytes.fromhex(os.environ[f"{name}_SIGNATURE_HEX"]),
    )


def connect():
    return psycopg.connect(
        host=os.environ["PGHOST"], port=os.environ["PGPORT"],
        dbname=os.environ["PGDATABASE"], user=os.environ["PGUSER"],
        password=os.environ["PGPASSWORD"], autocommit=False,
    )


def consume(connection, name: str):
    envelope, signature = vector(name)
    return connection.execute(
        "SELECT * FROM proof_envelope_v1.consume_signed_command(%s,%s)",
        (envelope, signature),
    ).fetchone()


def expect_rejected(connection, name: str):
    try:
        consume(connection, name)
    except Exception:
        connection.rollback()
        return
    connection.rollback()
    raise AssertionError(f"{name} was unexpectedly accepted")


def concurrent_distinct_commands_same_transfer():
    barrier = threading.Barrier(2)

    def worker(name: str):
        envelope, signature = vector(name)
        with connect() as connection:
            barrier.wait(timeout=10)
            try:
                row = connection.execute(
                    "SELECT * FROM proof_envelope_v1.consume_signed_command(%s,%s)",
                    (envelope, signature),
                ).fetchone()
                connection.commit()
                return ("ok", row)
            except Exception as exc:
                connection.rollback()
                return ("error", type(exc).__name__)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(worker, ("XFER_CONCURRENT_A", "XFER_CONCURRENT_B")))
    successes = [item for item in results if item[0] == "ok"]
    failures = [item for item in results if item[0] == "error"]
    if len(successes) != 1 or len(failures) != 1:
        raise AssertionError(f"two distinct commands did not serialize to one transfer: {results}")
    if successes[0][1] is None or successes[0][1][2] is not False:
        raise AssertionError(f"winning transfer command was not first-use: {results}")
    print("PASS: two independent signed commands racing one transfer produced one commit and one rejection.")


mode = os.environ.get("CATEGORY_TRANSFER_REJECTION")
with connect() as conn:
    if mode:
        if mode not in {
            "XFER_SUBMIT_REVOKED", "XFER_SUBMITTER_REVOKED",
            "XFER_DECISION_REVOKED_AUTH", "XFER_REVOKED_AUTH",
            "XFER_PERMISSION_REVOKED",
        }:
            raise AssertionError(f"unknown rejection mode: {mode}")
        expect_rejected(conn, mode)
        if mode == "XFER_DECISION_REVOKED_AUTH":
            row = conn.execute(
                "SELECT status,(SELECT count(*) FROM proof_envelope_v1.proof_catalog_category_transfer_decisions "
                "WHERE transfer_id=132) FROM proof_envelope_v1.proof_catalog_category_transfers WHERE id=132"
            ).fetchone()
            if row != ("SUBMITTED", 1):
                raise AssertionError(f"revoked first approval did not keep transfer pending: {row}")
        if mode == "XFER_SUBMIT_REVOKED":
            if conn.execute(
                "SELECT 1 FROM proof_envelope_v1.proof_catalog_category_transfers WHERE id=133"
            ).fetchone() is not None:
                raise AssertionError("unauthorized submitter created a transfer row")
        print(f"PASS: {mode} was rejected by current database authority re-evaluation.")
        raise SystemExit(0)

    for name in (
        "XFER_WRONG_ACTOR", "XFER_WRONG_TARGET", "XFER_WRONG_SCOPE",
        "XFER_UNAPPROVED", "XFER_NONLEAF", "XFER_TARGET_DRAFT_ONLY",
        "XFER_STALE_SOURCE", "XFER_BAD_AUTHORITY", "XFER_INACTIVE_REVIEWER",
        "XFER_MALFORMED_PAYLOAD",
    ):
        expect_rejected(conn, name)

    for name in (
        "XFER_FAILURE_PRODUCT_UPDATE", "XFER_FAILURE_HISTORY_INSERT",
        "XFER_FAILURE_TRANSFER_UPDATE", "XFER_FAILURE_AUDIT_INSERT",
        "XFER_FAILURE_OUTBOX_INSERT",
    ):
        expect_rejected(conn, name)

    envelope, _ = vector("XFER_VALID")
    command_id = decode(envelope).command_id
    first = consume(conn, "XFER_VALID")
    if first is None or first[2] is not False or first[0] != command_id:
        raise AssertionError(f"valid transfer did not commit under its signed command ID: {first}")
    conn.commit()

    retry = consume(conn, "XFER_VALID")
    if retry is None or retry[2] is not True or retry[:2] != first[:2]:
        raise AssertionError(f"exact transfer retry changed its durable outcome: {retry}")
    conn.commit()

    domain_tables = (
        "proof_envelope_v1.proof_catalog_categories",
        "proof_envelope_v1.proof_catalog_products",
        "proof_envelope_v1.proof_catalog_category_transfers",
        "proof_envelope_v1.proof_catalog_category_transfer_decisions",
        "proof_envelope_v1.proof_catalog_category_assignments",
    )
    for table in domain_tables:
        if not conn.execute("SELECT has_table_privilege(current_user,%s,'SELECT')", (table,)).fetchone()[0]:
            raise AssertionError(f"Runtime lacks required read-only access to {table}")
        for privilege in ("INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER"):
            if conn.execute("SELECT has_table_privilege(current_user,%s,%s)", (table, privilege)).fetchone()[0]:
                raise AssertionError(f"Runtime has {privilege} on protected transfer table {table}")
    for table in (
        "proof_envelope_v1.command_ledger",
        "proof_envelope_v1.nonce_ledger",
        "proof_envelope_v1.command_outcomes",
        "proof_envelope_v1.proof_catalog_audit_events",
        "proof_envelope_v1.proof_catalog_outbox_events",
    ):
        if conn.execute("SELECT has_table_privilege(current_user,%s,'SELECT')", (table,)).fetchone()[0]:
            raise AssertionError(f"Runtime can inspect verifier or event internals: {table}")
    for sequence in (
        "proof_envelope_v1.proof_catalog_category_transfer_id_seq",
        "proof_envelope_v1.proof_catalog_category_transfer_decision_id_seq",
    ):
        if not conn.execute("SELECT has_sequence_privilege(current_user,%s,'USAGE')", (sequence,)).fetchone()[0]:
            raise AssertionError(f"Runtime cannot reserve a signed aggregate ID from {sequence}")
    if not conn.execute(
        "SELECT has_function_privilege(current_user,"
        "'proof_envelope_v1.consume_signed_command(bytea,bytea)','EXECUTE')"
    ).fetchone()[0]:
        raise AssertionError("Runtime cannot execute the fixed consume API")

    for function in (
        "proof_envelope_v1.validate_signed_category_transfer_command(bytea,bytea)",
        "proof_envelope_v1.apply_signed_category_transfer_command(bytea,bytea,uuid,bytea)",
        "proof_envelope_v1.apply_signed_category_transfer_submit_command(bytea,bytea,uuid,bytea)",
        "proof_envelope_v1.apply_signed_category_transfer_decision_command(bytea,bytea,uuid,bytea)",
        "proof_envelope_v1.append_category_transfer_event(uuid,bigint,text,text,bigint,jsonb,jsonb,text,uuid,jsonb)",
    ):
        if conn.execute("SELECT has_function_privilege(current_user,%s,'EXECUTE')", (function,)).fetchone()[0]:
            raise AssertionError(f"Runtime can execute internal transfer helper {function}")

    concurrent_distinct_commands_same_transfer()

    reserved_transfers = [
        conn.execute("SELECT nextval('proof_envelope_v1.proof_catalog_category_transfer_id_seq')").fetchone()[0]
        for _ in range(4)
    ]
    reserved_decisions = [
        conn.execute("SELECT nextval('proof_envelope_v1.proof_catalog_category_transfer_decision_id_seq')").fetchone()[0]
        for _ in range(5)
    ]
    if reserved_transfers != [130,131,132,133] or reserved_decisions != [401,402,403,404,405]:
        raise AssertionError(
            f"Runtime sequence reservations differ from signed IDs: {reserved_transfers}, {reserved_decisions}"
        )

    submit = consume(conn, "XFER_LIFECYCLE_SUBMIT")
    if submit is None or submit[2] is not False:
        raise AssertionError(f"Category transfer SUBMIT failed: {submit}")
    submit_command_id = decode(vector("XFER_LIFECYCLE_SUBMIT")[0]).command_id
    conn.commit()
    transfer = conn.execute(
        "SELECT operation_id,status FROM proof_envelope_v1.proof_catalog_category_transfers WHERE id=130"
    ).fetchone()
    if transfer != (submit_command_id, "SUBMITTED"):
        raise AssertionError(f"SUBMIT did not create the signed request identity: {transfer}")
    submit_retry = consume(conn, "XFER_LIFECYCLE_SUBMIT")
    if submit_retry is None or submit_retry[2] is not True or submit_retry[:2] != submit[:2]:
        raise AssertionError(f"SUBMIT exact retry changed its outcome: {submit_retry}")
    conn.commit()

    source_approve = consume(conn, "XFER_LIFECYCLE_SOURCE_APPROVE")
    if source_approve is None or source_approve[2] is not False:
        raise AssertionError(f"SOURCE approval failed: {source_approve}")
    conn.commit()
    pending = conn.execute(
        "SELECT status,(SELECT count(*) FROM proof_envelope_v1.proof_catalog_category_transfer_decisions "
        "WHERE transfer_id=130) FROM proof_envelope_v1.proof_catalog_category_transfers WHERE id=130"
    ).fetchone()
    if pending != ("SUBMITTED", 1):
        raise AssertionError(f"One approval incorrectly completed the transfer: {pending}")
    source_retry = consume(conn, "XFER_LIFECYCLE_SOURCE_APPROVE")
    if source_retry is None or source_retry[2] is not True or source_retry[:2] != source_approve[:2]:
        raise AssertionError(f"SOURCE approval exact retry changed its outcome: {source_retry}")
    conn.commit()

    target_approve = consume(conn, "XFER_LIFECYCLE_TARGET_APPROVE")
    if target_approve is None or target_approve[2] is not False:
        raise AssertionError(f"TARGET approval failed: {target_approve}")
    conn.commit()
    approved = conn.execute(
        "SELECT status FROM proof_envelope_v1.proof_catalog_category_transfers WHERE id=130"
    ).fetchone()
    if approved != ("APPROVED",):
        raise AssertionError(f"Two exact side approvals did not approve the transfer: {approved}")

    applied = consume(conn, "XFER_LIFECYCLE_APPLY")
    if applied is None or applied[2] is not False:
        raise AssertionError(f"Approved lifecycle transfer did not apply: {applied}")
    conn.commit()
    applied_state = conn.execute(
        "SELECT t.status,p.category_id FROM proof_envelope_v1.proof_catalog_category_transfers t "
        "JOIN proof_envelope_v1.proof_catalog_products p ON p.id=t.product_id WHERE t.id=130"
    ).fetchone()
    if applied_state != ("COMMITTED",20):
        raise AssertionError(f"Full transfer lifecycle did not commit the Product change: {applied_state}")

    rejected_submit = consume(conn, "XFER_REJECT_SUBMIT")
    if rejected_submit is None or rejected_submit[2] is not False:
        raise AssertionError(f"Rejected-transfer SUBMIT failed: {rejected_submit}")
    conn.commit()
    rejected_decision = consume(conn, "XFER_REJECT_DECISION")
    if rejected_decision is None or rejected_decision[2] is not False:
        raise AssertionError(f"REJECT decision failed: {rejected_decision}")
    conn.commit()
    rejected_state = conn.execute(
        "SELECT t.status,p.category_id FROM proof_envelope_v1.proof_catalog_category_transfers t "
        "JOIN proof_envelope_v1.proof_catalog_products p ON p.id=t.product_id WHERE t.id=131"
    ).fetchone()
    if rejected_state != ("REJECTED",10):
        raise AssertionError(f"Rejected transfer changed Product category or remained open: {rejected_state}")

    pending_submit = consume(conn, "XFER_REVOKE_SUBMIT")
    if pending_submit is None or pending_submit[2] is not False:
        raise AssertionError(f"Revocation-race SUBMIT failed: {pending_submit}")
    conn.commit()
    first_approval = consume(conn, "XFER_REVOKE_SOURCE_APPROVE")
    if first_approval is None or first_approval[2] is not False:
        raise AssertionError(f"First approval before revocation failed: {first_approval}")
    conn.commit()
    pending_state = conn.execute(
        "SELECT status,(SELECT count(*) FROM proof_envelope_v1.proof_catalog_category_transfer_decisions "
        "WHERE transfer_id=132) FROM proof_envelope_v1.proof_catalog_category_transfers WHERE id=132"
    ).fetchone()
    if pending_state != ("SUBMITTED",1):
        raise AssertionError(f"First approval did not remain pending before revocation: {pending_state}")

    print("PASS: signed Category transfer SUBMIT, SOURCE/TARGET DECIDE, REJECT, and APPLY lifecycle.")
    print("PASS: Runtime can read application domain rows and reserve IDs, but has no direct protected DML.")
    print("PASS: signed Category transfer authorization, mutation, history, Audit/Outbox, replay, rollback, and Runtime isolation.")
