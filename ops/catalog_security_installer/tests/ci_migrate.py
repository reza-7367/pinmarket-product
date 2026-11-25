"""CI helper: apply the project's real Django migrations as pinmarket_migrator -> pinmarket_owner.

Mirrors devtools/postgres_privilege_proof/migrate.py (identity is asserted, fail-closed) but takes the
database name from DB_NAME so the Installer workflow can use its own disposable database.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "FreshMarket.settings")

import django  # noqa: E402

django.setup()

from django.core.management import call_command  # noqa: E402
from django.db import connection  # noqa: E402

options = dict(connection.settings_dict.get("OPTIONS") or {})
options["options"] = "-c role=pinmarket_owner -c search_path=public"
connection.settings_dict["OPTIONS"] = options
connection.ensure_connection()
with connection.cursor() as cursor:
    cursor.execute("SELECT session_user, current_user, current_database()")
    session_user, current_user, database = cursor.fetchone()
if session_user != "pinmarket_migrator" or current_user != "pinmarket_owner" or database != os.environ["DB_NAME"]:
    raise SystemExit(f"FAIL CLOSED: identity mismatch ({session_user!r}, {current_user!r}, {database!r})")
print(f"Migration identity verified: session_user={session_user} current_user={current_user} db={database}")
call_command("migrate", interactive=False, verbosity=1)
print("Django migrations completed.")
