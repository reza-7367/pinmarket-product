"""Two-connection PostgreSQL proof for signed-command idempotency races.

Run only in the disposable CI database after replay provisioning/runtime SQL.
"""
from __future__ import annotations

import os
from pathlib import Path
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from devtools.ed25519_envelope_proof.codec import decode


def run_pair(envelope_a: bytes, signature_a: bytes,
             envelope_b: bytes, signature_b: bytes, *,
             preflight_a: bool = False, preflight_b: bool = False):
    barrier = threading.Barrier(2)

    def consume(envelope: bytes, signature: bytes, preflight: bool):
        with psycopg.connect(
            host=os.environ["PGHOST"],
            port=os.environ["PGPORT"],
            dbname=os.environ["PGDATABASE"],
            user=os.environ["PGUSER"],
            password=os.environ["PGPASSWORD"],
            autocommit=False,
        ) as conn:
            barrier.wait(timeout=10)
            try:
                if preflight:
                    command = decode(envelope)
                    if command.target is None or command.target[0] != "CATEGORY":
                        raise AssertionError("Product preflight requires a CATEGORY target")
                    conn.execute(
                        "SELECT * FROM proof_envelope_v1.lock_product_create_authority(%s,%s,%s,%s)",
                        (command.actor_id, command.target[1], command.command_id, command.nonce),
                    ).fetchone()
                row = conn.execute(
                    "SELECT * FROM proof_envelope_v1.consume_signed_command(%s, %s)",
                    (envelope, signature),
                ).fetchone()
                conn.commit()
                return ("ok", row)
            except Exception as exc:  # expected for the losing nonce-race transaction
                diag = getattr(exc, "diag", None)
                constraint = getattr(diag, "constraint_name", None) if diag else None
                sqlstate = getattr(exc, "sqlstate", None)
                conn.rollback()
                return ("error", {
                    "type": type(exc).__name__,
                    "sqlstate": sqlstate,
                    "constraint": constraint,
                    "message": str(exc).splitlines()[0],
                })

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(consume, envelope_a, signature_a, preflight_a),
            pool.submit(consume, envelope_b, signature_b, preflight_b),
        ]
        return [future.result(timeout=30) for future in futures]


def env_bytes(name: str) -> bytes:
    return bytes.fromhex(os.environ[name])


# Race 1: same command ID + exact same envelope => one execution, one replay.
same = run_pair(
    env_bytes("CONCURRENT_ENVELOPE_HEX"),
    env_bytes("CONCURRENT_SIGNATURE_HEX"),
    env_bytes("CONCURRENT_ENVELOPE_HEX"),
    env_bytes("CONCURRENT_SIGNATURE_HEX"),
    preflight_a=os.environ.get("EXPECT_PRODUCT_RESULT") == "1",
)
if any(item[0] != "ok" for item in same):
    raise AssertionError(f"same-command race unexpectedly failed: {same}")
rows = [item[1] for item in same]
if sorted(bool(row[2]) for row in rows) != [False, True]:
    raise AssertionError(f"expected exactly one first-use and one replay: {rows}")
if rows[0][0] != rows[1][0] or rows[0][1] != rows[1][1]:
    raise AssertionError(f"same-command race returned different durable outcomes: {rows}")

if os.environ.get("EXPECT_PRODUCT_RESULT") == "1":
    if any(row[3] != "PRODUCT" or row[4] is None or row[5] is None for row in rows):
        raise AssertionError(f"Product-create replay did not return typed IDs: {rows}")
    if rows[0][4] != rows[1][4] or rows[0][5] != rows[1][5]:
        raise AssertionError(f"Product-create replay returned different Product/history IDs: {rows}")

# Race 2: distinct command IDs but the same globally unique nonce.
nonce_race = run_pair(
    env_bytes("NONCE_RACE_A_ENVELOPE_HEX"),
    env_bytes("NONCE_RACE_A_SIGNATURE_HEX"),
    env_bytes("NONCE_RACE_B_ENVELOPE_HEX"),
    env_bytes("NONCE_RACE_B_SIGNATURE_HEX"),
    preflight_a=os.environ.get("EXPECT_PRODUCT_RESULT") == "1",
)
if sum(item[0] == "ok" for item in nonce_race) != 1:
    raise AssertionError(f"nonce race must commit exactly one command: {nonce_race}")
if sum(item[0] == "error" for item in nonce_race) != 1:
    raise AssertionError(f"nonce race must reject exactly one command: {nonce_race}")
nonce_errors = [item[1] for item in nonce_race if item[0] == "error"]
if any(error["sqlstate"] != "23505" for error in nonce_errors):
    raise AssertionError(f"shared-nonce race must fail only on the unique nonce constraint, not a deadlock: {nonce_race}")

if os.environ.get("EXPECT_PRODUCT_RESULT") == "1":
    winner_rows = [item[1] for item in nonce_race if item[0] == "ok"]
    if len(winner_rows) != 1 or winner_rows[0][3] != "PRODUCT" or winner_rows[0][4] is None or winner_rows[0][5] is None:
        raise AssertionError(f"Product-create nonce race winner did not return typed IDs: {nonce_race}")

if os.environ.get("EXPECT_PRODUCT_RESULT") == "1":
    # Race 3: two distinct signed Product-create commands for the same Category and
    # different nonces. The Category row lock serializes them; both should commit.
    domain_race = run_pair(
        env_bytes("DOMAIN_RACE_A_ENVELOPE_HEX"),
        env_bytes("DOMAIN_RACE_A_SIGNATURE_HEX"),
        env_bytes("DOMAIN_RACE_B_ENVELOPE_HEX"),
        env_bytes("DOMAIN_RACE_B_SIGNATURE_HEX"),
    )
    if any(item[0] != "ok" for item in domain_race):
        raise AssertionError(f"distinct Product-create commands should both commit: {domain_race}")
    domain_rows = [item[1] for item in domain_race]
    if any(bool(row[2]) for row in domain_rows):
        raise AssertionError(f"distinct Product-create commands must both be first-use: {domain_rows}")
    if os.environ.get("EXPECT_PRODUCT_RESULT") == "1":
        if any(row[3] != "PRODUCT" or row[4] is None or row[5] is None for row in domain_rows):
            raise AssertionError(f"distinct Product-create race omitted typed IDs: {domain_rows}")
        if domain_rows[0][4] == domain_rows[1][4] or domain_rows[0][5] == domain_rows[1][5]:
            raise AssertionError(f"distinct Product-create commands reused Product/history IDs: {domain_rows}")
    

print("PASS: independent PostgreSQL sessions serialized mixed preflight/direct-consume replay, nonce, and distinct Product-create races without lock-order inversion.")
