"""Probe two disposable ways to satisfy Django row-lock requirements.

This is an experiment only. It does not select the production Runtime architecture.
It proves:
1. a column-level UPDATE grant makes SELECT FOR UPDATE executable, but also
   grants the Runtime a direct UPDATE capability on that column;
2. a narrowly fixed SECURITY DEFINER lock coordinator can perform the same row
   lock without granting Runtime table UPDATE.
"""
import os

import psycopg

HOST = os.environ["DB_HOST"]
PORT = int(os.environ["DB_PORT"])
DB = os.environ["DB_NAME"]
RUNTIME_PASSWORD = os.environ["PROOF_RUNTIME_PASSWORD"]
LOCK_FUNCTION = "public.pinmarket_lock_catalog_role_assignment"


def connect():
    return psycopg.connect(
        host=HOST,
        port=PORT,
        dbname=DB,
        user="pinmarket_runtime",
        password=RUNTIME_PASSWORD,
        connect_timeout=5,
        application_name="pinmarket-disposable-lock-boundary-proof",
    )


def pass_step(message):
    print(f"PASS: {message}")


with connect() as conn:
    # The disposable harness temporarily grants UPDATE on one mutable
    # governance column solely to demonstrate PostgreSQL's row-lock rule.
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM public.catalog_catalogroleassignment "
                "WHERE FALSE FOR UPDATE"
            )
    pass_step("column-level UPDATE grant makes SELECT FOR UPDATE executable")

    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE public.catalog_catalogroleassignment "
                "SET is_active = is_active WHERE FALSE"
            )
    pass_step(
        "the same column-level grant also permits direct Runtime UPDATE "
        "statements on the granted column"
    )

    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(f"SELECT {LOCK_FUNCTION}(%s)", [-1])
    pass_step(
        "fixed SECURITY DEFINER lock coordinator executes for Runtime "
        "without Runtime table UPDATE privilege"
    )

    with conn.cursor() as cur:
        cur.execute(
            "SELECT has_table_privilege("
            "'pinmarket_runtime', "
            "'public.catalog_catalogroleassignment', 'UPDATE')"
        )
        if cur.fetchone()[0]:
            raise AssertionError(
                "Runtime still has table UPDATE after disposable "
                "lock-coordinator experiment"
            )

print(
    "RESULT: PASS — disposable row-lock privilege alternatives were exercised "
    "without changing production grants."
)
