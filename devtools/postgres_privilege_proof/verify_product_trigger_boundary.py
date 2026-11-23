"""Prove Product creation can keep Runtime away from history-table DML.

The disposable proof changes only the isolated database trigger function to
SECURITY DEFINER. It then connects as the real Runtime role and proves:
- Product INSERT succeeds;
- the trigger creates exactly one INITIAL history row;
- direct Runtime INSERT into ProductCategoryAssignment remains denied.

This is an architecture experiment only; it never changes production objects.
"""
import json
import os
from pathlib import Path

import psycopg

HOST = os.environ["DB_HOST"]
PORT = int(os.environ["DB_PORT"])
DB = os.environ["DB_NAME"]
PASSWORD = os.environ["PROOF_RUNTIME_PASSWORD"]
STATE = json.loads(Path(os.environ["PROOF_STATE_FILE"]).read_text(encoding="utf-8"))
ACTOR_ID = int(STATE["actor_id"])
CATEGORY_ID = int(STATE["category_id"])


def connect():
    return psycopg.connect(
        host=HOST,
        port=PORT,
        dbname=DB,
        user="pinmarket_runtime",
        password=PASSWORD,
        connect_timeout=5,
        application_name="pinmarket-disposable-product-trigger-proof",
    )


with connect() as conn:
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO public.catalog_product "
                "(lifecycle_status, lifecycle_changed_at, lifecycle_changed_by_id, "
                "created_at, created_by_id, category_id, current_published_revision_id) "
                "VALUES ('ACTIVE', NULL, NULL, clock_timestamp(), %s, %s, NULL) "
                "RETURNING id",
                (ACTOR_ID, CATEGORY_ID),
            )
            product_id = cur.fetchone()[0]

            cur.execute(
                "SELECT assignment_type, product_id, category_id, assigned_by_id "
                "FROM public.catalog_productcategoryassignment "
                "WHERE product_id = %s",
                (product_id,),
            )
            rows = cur.fetchall()
            if rows != [("INITIAL", product_id, CATEGORY_ID, ACTOR_ID)]:
                raise AssertionError(f"unexpected INITIAL history rows: {rows!r}")

    with conn.transaction():
        try:
            # Use a savepoint so the expected permission error does not leave
            # the surrounding transaction in PostgreSQL's aborted state.
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        "INSERT INTO public.catalog_productcategoryassignment "
                        "(event_id, assignment_type, created_at, assigned_by_id, "
                        "product_id, category_id, previous_category_id) "
                        "VALUES (gen_random_uuid(), 'INITIAL', clock_timestamp(), %s, %s, %s, NULL)",
                        (ACTOR_ID, product_id, CATEGORY_ID),
                    )
        except psycopg.errors.InsufficientPrivilege as exc:
            if exc.sqlstate != "42501":
                raise
        else:
            raise AssertionError("Runtime direct history INSERT unexpectedly succeeded")

print(
    "RESULT: PASS — Runtime Product INSERT succeeded through a SECURITY DEFINER "
    "initial-history trigger while direct history INSERT remained denied."
)
