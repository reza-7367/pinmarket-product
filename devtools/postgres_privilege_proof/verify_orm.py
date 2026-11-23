"""Verify ORM bulk writes are denied by PostgreSQL, not only by model save guards."""
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "FreshMarket.settings")

import django

django.setup()

from django.db import DatabaseError, connection, transaction
from catalog.models import CatalogRole, CatalogRoleAssignment

connection.ensure_connection()
with connection.cursor() as cursor:
    cursor.execute("SELECT session_user, current_user, current_database()")
    identity = cursor.fetchone()
if identity != ("pinmarket_runtime", "pinmarket_runtime", "pinmarket_proof"):
    raise SystemExit(f"FAIL CLOSED: ORM proof is not using Runtime identity: {identity!r}")

state = {
    "actor_id": int(os.environ["PROOF_ACTOR_ID"]),
    "target_user_id": int(os.environ["PROOF_TARGET_USER_ID"]),
    "scope_id": int(os.environ["PROOF_SCOPE_ID"]),
}

try:
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config('pinmarket.catalog_assignment_write', 'on', true)")
        CatalogRoleAssignment.objects.bulk_create([
            CatalogRoleAssignment(
                user_id=state["target_user_id"],
                role=CatalogRole.EDITOR,
                scope_id=state["scope_id"],
                is_active=True,
                created_by_id=state["actor_id"],
            )
        ])
except DatabaseError as exc:
    cause = exc.__cause__
    sqlstate = getattr(cause, "sqlstate", None)
    if sqlstate != "42501":
        raise SystemExit(f"FAIL: expected PostgreSQL insufficient_privilege (42501), got {sqlstate}: {exc}")
    print("PASS: Django ORM bulk_create is denied by PostgreSQL even after Runtime sets the legacy GUC.")
else:
    raise SystemExit("FAIL: Django ORM bulk_create unexpectedly wrote a CatalogRoleAssignment.")

try:
    CatalogRoleAssignment.objects.filter(pk=-1).update(is_active=False)
except DatabaseError as exc:
    cause = exc.__cause__
    sqlstate = getattr(cause, "sqlstate", None)
    if sqlstate != "42501":
        raise SystemExit(f"FAIL: expected PostgreSQL insufficient_privilege (42501), got {sqlstate}: {exc}")
    print("PASS: Django ORM QuerySet.update is denied by PostgreSQL.")
else:
    raise SystemExit("FAIL: Django ORM QuerySet.update unexpectedly succeeded.")

print("RESULT: ORM Runtime denial checks passed.")
