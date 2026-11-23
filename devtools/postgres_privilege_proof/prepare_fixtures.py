"""Create minimal proof-only actors and a GLOBAL scope in the disposable database."""
import json
import os
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "FreshMarket.settings")

import django

django.setup()

from django.contrib.auth import get_user_model
from django.db import connection
from catalog.models import Category, CatalogScope, CatalogScopeType, catalog_scope_write

options = dict(connection.settings_dict.get("OPTIONS") or {})
options["options"] = "-c role=pinmarket_owner -c search_path=public"
connection.settings_dict["OPTIONS"] = options
connection.ensure_connection()
with connection.cursor() as cursor:
    cursor.execute("SELECT session_user, current_user, current_database()")
    session_user, current_user, database = cursor.fetchone()
if session_user != "pinmarket_migrator" or current_user != "pinmarket_owner" or database != "pinmarket_proof":
    raise SystemExit("FAIL CLOSED: fixture connection is not the disposable owner session")

User = get_user_model()
actor = User.objects.create_user(mobile="+989120000001", password=None)
target = User.objects.create_user(mobile="+989120000002", password="proof-only-not-a-real-account")
with catalog_scope_write():
    scope = CatalogScope.objects.create(scope_type=CatalogScopeType.GLOBAL)
category = Category.objects.create(created_by=actor)

state_path = Path(os.environ["PROOF_STATE_FILE"])
state_path.write_text(json.dumps({
    "actor_id": actor.pk,
    "target_user_id": target.pk,
    "scope_id": scope.pk,
    "category_id": category.pk,
}, separators=(",", ":")), encoding="utf-8")
state_path.chmod(0o600)
print("Disposable fixtures created (two synthetic users and one GLOBAL scope).")
