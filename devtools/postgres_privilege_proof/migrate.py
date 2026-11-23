"""Apply project migrations in the disposable proof DB as pinmarket_owner via migrator."""
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "FreshMarket.settings")

import django

django.setup()

from django.core.management import call_command
from django.db import connection

options = dict(connection.settings_dict.get("OPTIONS") or {})
options["options"] = "-c role=pinmarket_owner -c search_path=public"
connection.settings_dict["OPTIONS"] = options
connection.ensure_connection()

with connection.cursor() as cursor:
    cursor.execute("SELECT session_user, current_user, current_database()")
    session_user, current_user, database = cursor.fetchone()

if session_user != "pinmarket_migrator" or current_user != "pinmarket_owner" or database != "pinmarket_proof":
    raise SystemExit(
        "FAIL CLOSED: migration connection identity mismatch "
        f"(session_user={session_user!r}, current_user={current_user!r}, database={database!r})"
    )

print("Migration identity verified: session_user=pinmarket_migrator current_user=pinmarket_owner")
call_command("migrate", interactive=False, verbosity=1)
print("Disposable Django migrations completed.")
