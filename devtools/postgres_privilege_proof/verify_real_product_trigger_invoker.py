"""Prove the real 0038 SECURITY INVOKER trigger cannot write history as Runtime.

The disposable runner grants only Product INSERT/sequence temporarily, then this
test attempts a real Product insert before replacing the migration trigger.
The expected history-table permission failure demonstrates the actual migration
boundary; it is not a proposed production grant.
"""
import json
import os
from pathlib import Path

import psycopg
from psycopg.errors import InsufficientPrivilege

state = json.loads(Path(os.environ["PROOF_STATE_FILE"]).read_text(encoding="utf-8"))
connect_args = {
    "host": os.environ["DB_HOST"],
    "port": int(os.environ["DB_PORT"]),
    "dbname": os.environ["DB_NAME"],
    "user": "pinmarket_runtime",
    "password": os.environ["PROOF_RUNTIME_PASSWORD"],
    "connect_timeout": 5,
    "application_name": "pinmarket-real-migration-invoker-trigger-proof",
}

with psycopg.connect(**connect_args) as conn:
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                "SELECT p.prosecdef FROM pg_proc p "
                "JOIN pg_namespace n ON n.oid=p.pronamespace "
                "WHERE n.nspname='public' "
                "AND p.proname='catalog_product_category_initial_assignment_fn' "
                "AND p.pronargs=0"
            )
            row = cur.fetchone()
            if row != (False,):
                raise AssertionError(f"expected real migration trigger to be SECURITY INVOKER, got {row!r}")

            try:
                with conn.transaction():
                    cur.execute(
                        "INSERT INTO public.catalog_product "
                        "(lifecycle_status, lifecycle_changed_at, lifecycle_changed_by_id, "
                        "created_at, created_by_id, category_id, current_published_revision_id) "
                        "VALUES ('ACTIVE', NULL, NULL, clock_timestamp(), %s, %s, NULL) "
                        "RETURNING id",
                        (int(state["actor_id"]), int(state["category_id"])),
                    )
                    cur.fetchone()
            except InsufficientPrivilege as exc:
                if exc.sqlstate != "42501":
                    raise
                message = str(exc).lower()
                if "catalog_productcategoryassignment" not in message:
                    raise AssertionError(
                        "Product insert failed for a reason other than the real trigger's "
                        f"history-table privilege dependency: {exc}"
                    ) from exc
            else:
                raise AssertionError(
                    "real SECURITY INVOKER trigger unexpectedly inserted history "
                    "without Runtime history-table privileges"
                )

print(
    "RESULT: PASS — actual 0038 SECURITY INVOKER trigger reaches the history INSERT "
    "and fails closed for Runtime lacking ProductCategoryAssignment INSERT."
)
