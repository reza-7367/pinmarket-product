"""Two-session proof that key lifecycle row locks serialize consume vs revocation.

Run only in the disposable PostgreSQL 18 CI database after replay provisioning.
"""
from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import psycopg


def connect(user: str, password: str):
    return psycopg.connect(
        host=os.environ["PGHOST"],
        port=os.environ["PGPORT"],
        dbname=os.environ["PGDATABASE"],
        user=user,
        password=password,
        autocommit=False,
    )


def consume(conn, envelope: bytes, signature: bytes):
    return conn.execute(
        "SELECT * FROM proof_envelope_v1.consume_signed_command(%s, %s)",
        (envelope, signature),
    ).fetchone()


def env_bytes(name: str) -> bytes:
    return bytes.fromhex(os.environ[name])


runtime_password = os.environ["PGPASSWORD"]
admin_password = os.environ["KEY_ADMIN_PASSWORD"]

# Case A: protected consumption locks the key first. Revocation must wait
# until the enclosing transaction commits; the already-authorized consume
# succeeds exactly once. Subsequent retries must not bypass revocation.
consume_envelope = env_bytes("RACE_CONSUME_ENVELOPE_HEX")
consume_signature = env_bytes("RACE_CONSUME_SIGNATURE_HEX")
consume_ready = threading.Event()
allow_consume_commit = threading.Event()
revoke_started = threading.Event()
revoke_finished = threading.Event()
consume_result: dict[str, object] = {}


def consume_then_commit():
    with connect("pinmarket_envelope_runtime", runtime_password) as conn:
        row = consume(conn, consume_envelope, consume_signature)
        consume_result["row"] = row
        consume_ready.set()
        if not allow_consume_commit.wait(timeout=15):
            raise TimeoutError("test did not release the consuming transaction")
        conn.commit()
        return row


def revoke_after_consume():
    if not consume_ready.wait(timeout=15):
        raise TimeoutError("protected consume did not acquire its key lock")
    with connect("pinmarket_key_admin", admin_password) as conn:
        revoke_started.set()
        conn.execute(
            "UPDATE proof_envelope_v1.public_keys SET status = 'REVOKED' "
            "WHERE key_id = 'race-consume-first'"
        )
        conn.commit()
        revoke_finished.set()


with ThreadPoolExecutor(max_workers=2) as pool:
    consume_future = pool.submit(consume_then_commit)
    revoke_future = pool.submit(revoke_after_consume)
    if not consume_ready.wait(timeout=15):
        raise TimeoutError("protected consume did not finish before revocation")
    if not revoke_started.wait(timeout=15):
        raise TimeoutError("revocation worker did not start")
    time.sleep(0.25)
    if revoke_finished.is_set():
        raise AssertionError("revocation did not wait for the protected key row lock")
    allow_consume_commit.set()
    first_row = consume_future.result(timeout=15)
    revoke_future.result(timeout=15)

if bool(first_row[2]) is not False:
    raise AssertionError(f"first protected consume was unexpectedly a replay: {first_row}")

try:
    with connect("pinmarket_envelope_runtime", runtime_password) as conn:
        consume(conn, consume_envelope, consume_signature)
        conn.commit()
except Exception:
    pass
else:
    raise AssertionError("exact retry bypassed a key revocation committed after first use")

# Case B: revocation locks and commits first. A concurrent protected consume
# must wait, re-read the now-REVOKED row, and reject without reserving a command.
revoke_locked = threading.Event()
allow_revoke_commit = threading.Event()
consume_started = threading.Event()
consume_finished = threading.Event()
second_result: dict[str, object] = {}


def revoke_before_consume():
    with connect("pinmarket_key_admin", admin_password) as conn:
        conn.execute(
            "UPDATE proof_envelope_v1.public_keys SET status = 'REVOKED' "
            "WHERE key_id = 'race-revoke-first'"
        )
        revoke_locked.set()
        if not allow_revoke_commit.wait(timeout=15):
            raise TimeoutError("test did not release the revocation transaction")
        conn.commit()


def consume_after_revoke_lock():
    if not revoke_locked.wait(timeout=15):
        raise TimeoutError("revocation did not acquire its key row lock")
    with connect("pinmarket_envelope_runtime", runtime_password) as conn:
        consume_started.set()
        try:
            consume(
                conn,
                env_bytes("RACE_REVOKE_ENVELOPE_HEX"),
                env_bytes("RACE_REVOKE_SIGNATURE_HEX"),
            )
            conn.commit()
            second_result["accepted"] = True
        except Exception as exc:
            conn.rollback()
            second_result["error"] = type(exc).__name__
        finally:
            consume_finished.set()


with ThreadPoolExecutor(max_workers=2) as pool:
    revoke_future = pool.submit(revoke_before_consume)
    consume_future = pool.submit(consume_after_revoke_lock)
    if not consume_started.wait(timeout=15):
        raise TimeoutError("runtime consume did not start behind the revocation lock")
    time.sleep(0.25)
    if consume_finished.is_set():
        raise AssertionError("protected consume did not wait for the revocation row lock")
    allow_revoke_commit.set()
    revoke_future.result(timeout=15)
    consume_future.result(timeout=15)

if second_result.get("accepted") is True or "error" not in second_result:
    raise AssertionError(f"consume accepted a key revoked before verification: {second_result}")

print(
    "PASS: key row locks serialized both consume-first and revoke-first races; "
    "revoked-key retries and post-revocation consumes were rejected."
)
