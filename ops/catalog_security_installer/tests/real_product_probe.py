"""Django probe for the real-schema legacy Product test (run as a subprocess; never imported by unittest).

    python real_product_probe.py seed|create|direct-history-insert|call-protected-function

Database identity comes from DB_USER/DB_PASSWORD/DB_HOST/DB_PORT/DB_NAME (FreshMarket.settings); no `role=` override
is applied, so `create` really runs as the connecting login role (pinmarket_runtime in the test).
Prints exactly one JSON line.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "FreshMarket.settings")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.db import connection, transaction  # noqa: E402
from django.db.utils import Error as DbError  # noqa: E402


def sqlstate(exc):
    cause = exc.__cause__ or exc
    return getattr(cause, "sqlstate", None) or getattr(cause, "pgcode", None)


def emit(**payload):
    payload["session_user"] = None
    try:
        with connection.cursor() as cur:
            cur.execute("SELECT session_user")
            payload["session_user"] = cur.fetchone()[0]
    except DbError:
        pass
    print(json.dumps(payload, default=str))


def main(mode):
    assert settings.CATALOG_SIGNED_PRODUCT_CREATE_ENABLED is False, "the signed path must stay disabled in this test"
    if mode == "seed":
        from django.contrib.auth import get_user_model
        from catalog.models import Category

        user = get_user_model().objects.create_superuser(mobile="09121234567", password=None)
        call_command("bootstrap_catalog_admin", user_id=user.pk, verbosity=0)
        category = Category.objects.create()
        emit(ok=True, user_id=user.pk, category_id=category.pk)
        return
    if mode == "create":
        from django.contrib.auth import get_user_model
        from catalog.services.revisions import create_product

        user = get_user_model().objects.get(pk=int(os.environ["PROBE_USER_ID"]))
        try:
            product = create_product(category_id=int(os.environ["PROBE_CATEGORY_ID"]), actor=user)
        except DbError as exc:
            emit(ok=False, error=type(exc).__name__, sqlstate=sqlstate(exc), message=str(exc)[:400])
            return
        emit(ok=True, product_id=product.pk)
        return
    if mode == "direct-history-insert":
        try:
            with transaction.atomic(), connection.cursor() as cur:
                cur.execute(
                    "INSERT INTO catalog_productcategoryassignment "
                    "(assignment_type, event_id, created_at, assigned_by_id, product_id, category_id) "
                    "VALUES ('INITIAL', gen_random_uuid(), now(), %s, %s, %s)",
                    [int(os.environ["PROBE_USER_ID"]), int(os.environ["PROBE_PRODUCT_ID"]), int(os.environ["PROBE_CATEGORY_ID"])])
        except DbError as exc:
            emit(ok=False, error=type(exc).__name__, sqlstate=sqlstate(exc), message=str(exc)[:400])
            return
        emit(ok=True)
        return
    if mode == "call-protected-function":
        try:
            with transaction.atomic(), connection.cursor() as cur:
                cur.execute("SELECT public.catalog_product_category_initial_assignment_fn()")
        except DbError as exc:
            emit(ok=False, error=type(exc).__name__, sqlstate=sqlstate(exc), message=str(exc)[:400])
            return
        emit(ok=True)
        return
    raise SystemExit(f"unknown mode {mode}")


main(sys.argv[1])
