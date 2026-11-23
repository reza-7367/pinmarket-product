"""Prove temporary Product INSERT/sequence grants are absent after P8 cleanup.

This is a negative privilege assertion for the disposable PostgreSQL proof.
It does not prove the future signed Product-create operation exists.
"""
import json
import os
from pathlib import Path

import psycopg
from psycopg.errors import InsufficientPrivilege

HOST = os.environ["DB_HOST"]
PORT = int(os.environ["DB_PORT"])
DB = os.environ["DB_NAME"]
PASSWORD = os.environ["PROOF_RUNTIME_PASSWORD"]
STATE = json.loads(Path(os.environ["PROOF_STATE_FILE"]).read_text(encoding="utf-8"))
ACTOR_ID = int(STATE["actor_id"])
CATEGORY_ID = int(STATE["category_id"])

with psycopg.connect(
    host=HOST,
    port=PORT,
    dbname=DB,
    user="pinmarket_runtime",
    password=PASSWORD,
    connect_timeout=5,
    application_name="pinmarket-disposable-product-insert-denial-proof",
    autocommit=True,
) as conn:
    table_insert = conn.execute(
        "SELECT has_table_privilege(current_user, 'public.catalog_product', 'INSERT')"
    ).fetchone()[0]
    sequence_usage = conn.execute(
        "SELECT has_sequence_privilege(current_user, 'public.catalog_product_id_seq', 'USAGE')"
    ).fetchone()[0]
    if table_insert or sequence_usage:
        raise AssertionError(
            f"temporary Product grants were not revoked: INSERT={table_insert}, "
            f"sequence USAGE={sequence_usage}"
        )

    try:
        conn.execute(
            "INSERT INTO public.catalog_product (category_id, created_by_id) "
            "VALUES (%s, %s)",
            (CATEGORY_ID, ACTOR_ID),
        )
    except InsufficientPrivilege as exc:
        if exc.sqlstate != "42501":
            raise
    else:
        raise AssertionError("Runtime direct Product INSERT unexpectedly succeeded")

    try:
        conn.execute("SELECT nextval('public.catalog_product_id_seq')")
    except InsufficientPrivilege as exc:
        if exc.sqlstate != "42501":
            raise
    else:
        raise AssertionError("Runtime direct Product sequence access unexpectedly succeeded")

print(
    "RESULT: PASS — temporary Product INSERT/sequence grants were revoked; "
    "Runtime direct Product INSERT and sequence use are denied."
)
