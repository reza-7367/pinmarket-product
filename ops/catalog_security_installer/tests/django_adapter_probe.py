"""Django probe: the real adapter against the real installed schema, as the Runtime role (subprocess; never imported by unittest).

    python django_adapter_probe.py seed|scenarios

`seed` runs as the connecting superuser. `scenarios` re-authenticates every connection as pinmarket_runtime
(SET SESSION AUTHORIZATION), so every ORM read and the single consume_signed_command call run with Runtime privileges.
The Feature Flag stays OFF (the adapter is called directly; create_product routing uses override_settings in-process only).
Prints exactly one JSON line.
"""
import json
import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "FreshMarket.settings")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.core.exceptions import PermissionDenied  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.db import DatabaseError, connection, transaction  # noqa: E402
from django.db.backends.signals import connection_created  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.utils import override_settings  # noqa: E402
from catalog.security.signer_client import SignerRejected  # noqa: E402


def as_runtime(sender, connection, **kwargs):
    with connection.cursor() as cur:
        cur.execute("SET SESSION AUTHORIZATION pinmarket_runtime")


def sqlstate(exc):
    cause = exc.__cause__ or exc
    return getattr(cause, "sqlstate", None) or getattr(cause, "pgcode", None)


def count(sql):
    with connection.cursor() as cur:
        cur.execute(sql)
        return cur.fetchone()[0]


def observe(sql):
    """Test OBSERVER only: read a table the Runtime role is deliberately NOT granted (the adapter never touches it). The connection's session user is the
    CI superuser; we step out of the Runtime identity for this one read and step back in. The production provisioning script is not widened for this."""
    with connection.cursor() as cur:
        cur.execute("RESET SESSION AUTHORIZATION")
        try:
            cur.execute(sql)
            return cur.fetchone()[0]
        finally:
            cur.execute("SET SESSION AUTHORIZATION pinmarket_runtime")


def main(mode):
    assert settings.CATALOG_SIGNED_PRODUCT_CREATE_ENABLED is False, "Feature Flag must stay OFF"
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import update_last_login
    from django.contrib.auth.signals import user_logged_in
    from catalog.models import Category

    if mode == "seed":
        user = get_user_model().objects.create_superuser(mobile="09121234567", password=None)
        call_command("bootstrap_catalog_admin", user_id=user.pk, verbosity=0)
        other = Category.objects.create()
        outsider = get_user_model().objects.create_user(mobile="09127654321", password=None)
        category = Category.objects.create()
        print(json.dumps({"ok": True, "user_id": user.pk, "outsider_id": outsider.pk,
                          "category_id": category.pk, "other_category_id": other.pk}))
        return

    connection_created.connect(as_runtime)
    if mode == "call":
        # one adapter call; PROBE_FORCE_SCOPE="<type code>:<id>" bypasses the adapter's read-only hint so the
        # database's own re-authorization (RP-2) is what answers
        from catalog.services import authorization, signed_product_create as spc
        user = get_user_model().objects.get(pk=int(os.environ["PROBE_USER_ID"]))
        if os.environ.get("PROBE_FORCE_SCOPE"):
            code, sid = (int(x) for x in os.environ["PROBE_FORCE_SCOPE"].split(":"))
            authorization.resolve_product_create_authority = lambda a, c: (code, sid)
        try:
            with transaction.atomic():
                product = spc.create_product_signed(category_id=int(os.environ["PROBE_CATEGORY_ID"]), actor=user,
                                                    command_id=uuid.UUID(os.environ["PROBE_COMMAND_ID"]))
            print(json.dumps({"ok": True, "product_id": product.pk}))
        except PermissionDenied:
            print(json.dumps({"ok": False, "error": "PermissionDenied"}))
        except SignerRejected:
            print(json.dumps({"ok": False, "error": "SignerRejected"}))
        except spc.SignedCommandRejected as exc:
            print(json.dumps({"ok": False, "error": "SignedCommandRejected", "sqlstate": exc.sqlstate}))
        return
    from catalog.models import Product
    from catalog.services import authorization, signed_product_create as spc
    from catalog.services.revisions import create_product

    user = get_user_model().objects.get(pk=int(os.environ["PROBE_USER_ID"]))
    outsider = get_user_model().objects.get(pk=int(os.environ["PROBE_OUTSIDER_ID"]))
    category_id = int(os.environ["PROBE_CATEGORY_ID"])
    out = {}
    with connection.cursor() as cur:
        cur.execute("SELECT session_user, current_user")
        out["identity"] = list(cur.fetchone())

    def call(**kw):
        try:
            with transaction.atomic():
                product = spc.create_product_signed(**kw)
            return {"ok": True, "product_id": product.pk}
        except PermissionDenied as exc:
            return {"ok": False, "error": "PermissionDenied"}
        except SignerRejected:
            return {"ok": False, "error": "SignerRejected"}
        except spc.SignedCommandRejected as exc:
            return {"ok": False, "error": "SignedCommandRejected", "sqlstate": exc.sqlstate}
        except DatabaseError as exc:
            return {"ok": False, "error": type(exc).__name__, "sqlstate": sqlstate(exc), "message": str(exc)[:300]}

    out["products_before"] = count("SELECT count(*) FROM catalog_product")
    out["runtime_has_insert"] = count("SELECT has_table_privilege('pinmarket_runtime','public.catalog_product','INSERT')::int")

    cid = uuid.uuid4()
    first = call(category_id=category_id, actor=user, command_id=cid)
    replay = call(category_id=category_id, actor=user, command_id=cid)
    out["first"], out["replay"] = first, replay
    out["history_rows"] = observe(f"SELECT count(*) FROM catalog_productcategoryassignment WHERE product_id = {first.get('product_id', 0)} AND assignment_type='INITIAL'")
    out["products_after_replay"] = count("SELECT count(*) FROM catalog_product")

    out["fresh_a"] = call(category_id=category_id, actor=user, command_id=uuid.uuid4())
    out["fresh_b"] = call(category_id=category_id, actor=user, command_id=uuid.uuid4())
    out["outsider"] = call(category_id=category_id, actor=outsider, command_id=uuid.uuid4())
    out["missing_category"] = call(category_id=category_id + 100000, actor=user, command_id=uuid.uuid4())

    # stale / wrong Scope claim: the database re-decides (PM001) - the adapter's hint is not an authorization
    real_resolve = authorization.resolve_product_create_authority
    kind, sid = real_resolve(user, category_id)
    authorization.resolve_product_create_authority = lambda a, c: ((2 if kind == 1 else 1), sid)
    try:
        out["wrong_scope"] = call(category_id=category_id, actor=user, command_id=uuid.uuid4())
    finally:
        authorization.resolve_product_create_authority = real_resolve

    # unknown signing key -> generic verification failure
    with override_settings(CATALOG_SIGNING_KEY_ID="no-such-key"):
        out["unknown_key"] = call(category_id=category_id, actor=user, command_id=uuid.uuid4())

    # routing through create_product only when the flag is on (in-process override; the environment flag stays OFF)
    with override_settings(CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=True):
        cid2 = uuid.uuid4()
        with transaction.atomic():
            p1 = create_product(category_id=category_id, actor=user, command_id=cid2)
        with transaction.atomic():
            p2 = create_product(category_id=category_id, actor=user, command_id=cid2)
        out["routed"] = [p1.pk, p2.pk]

    # outside an outer transaction the adapter refuses before touching the database
    try:
        spc.create_product_signed(category_id=category_id, actor=user, command_id=uuid.uuid4())
        out["no_atomic"] = "no error"
    except RuntimeError:
        out["no_atomic"] = "RuntimeError"

    # replay after the authority is revoked: re-authorization must deny and return nothing
    out["after_state"] = {"products": count("SELECT count(*) FROM catalog_product")}

    # Exercise the real browser-facing form, DB-backed server session and
    # signed adapter while every Django DB connection is SESSION AUTHORIZATION pinmarket_runtime.
    client = Client(HTTP_HOST="localhost")
    # Django's default user_logged_in receiver updates accounts_user.last_login.
    # That is unrelated to this form/session proof and would require broadening
    # Runtime beyond its intentionally read-only identity-table grant.
    user_logged_in.disconnect(dispatch_uid="update_last_login")
    try:
        client.force_login(user)
    finally:
        user_logged_in.connect(update_last_login, dispatch_uid="update_last_login", weak=False)
    before_form = count("SELECT count(*) FROM catalog_product")
    with override_settings(CATALOG_SIGNED_PRODUCT_CREATE_ENABLED=True):
        get_response = client.get("/catalog/products/create/")
        intent_id = client.session.get("catalog_product_create_current")
        form_payload = {"category": str(category_id), "command_id": intent_id}
        first_response = client.post("/catalog/products/create/", form_payload)
        after_first = count("SELECT count(*) FROM catalog_product")
        replay_response = client.post("/catalog/products/create/", form_payload)
        after_replay = count("SELECT count(*) FROM catalog_product")
        changed_payload = client.post(
            "/catalog/products/create/",
            {"category": os.environ["PROBE_OTHER_CATEGORY_ID"], "command_id": intent_id},
        )
        after_changed = count("SELECT count(*) FROM catalog_product")
    out["form_create"] = {
        "get_status": get_response.status_code,
        "first_status": first_response.status_code,
        "replay_status": replay_response.status_code,
        "changed_payload_status": changed_payload.status_code,
        "product_delta": after_first - before_form,
        "replay_delta": after_replay - after_first,
        "changed_payload_delta": after_changed - after_replay,
    }
    print(json.dumps(out, default=str))


if __name__ == "__main__":
    main(sys.argv[1])
