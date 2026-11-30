"""Catalog Product identity entry point with durable server-side retry intent."""
from __future__ import annotations

import uuid

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError
from django.http import HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from catalog.forms import CatalogProductCreateForm
from catalog.security.signer_client import SignerRejected, SignerUnavailable
from catalog.services.revisions import create_product
from catalog.services.signed_product_create import SignedCommandRejected

_SESSION_INTENT_KEY = "catalog_product_create_intent"


def _form_for_intent(request, *, force_new=False):
    intent = request.session.get(_SESSION_INTENT_KEY)
    if (
        force_new
        or not isinstance(intent, dict)
        or intent.get("actor_id") != request.user.pk
    ):
        command_id = uuid.uuid4()
        intent = {
            "command_id": str(command_id),
            "actor_id": request.user.pk,
            "category_id": None,
        }
        request.session[_SESSION_INTENT_KEY] = intent
        # Persist the server-side intent before rendering the form. The browser
        # carries only the opaque UUID; no authorization decision is stored there.
        request.session.save()
    else:
        command_id = uuid.UUID(intent["command_id"])
    initial = {"command_id": command_id}
    if intent.get("category_id") is not None:
        initial["category"] = intent["category_id"]
    return CatalogProductCreateForm(initial=initial)


@login_required
@require_http_methods(["GET", "POST"])
def product_create(request):
    if not settings.CATALOG_SIGNED_PRODUCT_CREATE_ENABLED:
        return HttpResponse(
            "ایجاد هویت محصول از مسیر امضاشده فعلاً فعال نیست.",
            status=503,
            content_type="text/plain; charset=utf-8",
        )

    if request.method == "GET":
        form = _form_for_intent(request, force_new=request.GET.get("new") == "1")
        return render(request, "catalog/product_create.html", {"form": form})

    form = CatalogProductCreateForm(request.POST)
    if not form.is_valid():
        return render(request, "catalog/product_create.html", {"form": form}, status=400)

    command_id = form.cleaned_data["command_id"]
    category = form.cleaned_data["category"]
    intent = request.session.get(_SESSION_INTENT_KEY)

    if (
        not isinstance(intent, dict)
        or intent.get("command_id") != str(command_id)
        or intent.get("actor_id") != request.user.pk
    ):
        form.add_error(None, "درخواست ایجاد محصول معتبر یا متعلق به این نشست نیست. فرم تازه‌ای باز کنید.")
        return render(request, "catalog/product_create.html", {"form": form}, status=400)

    bound_category_id = intent.get("category_id")
    if bound_category_id is not None and bound_category_id != category.pk:
        form.add_error(None, "شناسه درخواست قبلاً به دسته‌بندی دیگری متصل شده است؛ برای تغییر دسته، فرم تازه‌ای باز کنید.")
        return render(request, "catalog/product_create.html", {"form": form}, status=409)

    if bound_category_id is None:
        intent["category_id"] = category.pk
        request.session[_SESSION_INTENT_KEY] = intent
        # Commit the semantic binding before attempting the signed command.
        # A lost response or browser retry therefore reuses the same command ID
        # and cannot repurpose it for a different category.
        request.session.save()

    try:
        product = create_product(
            category_id=category.pk,
            actor=request.user,
            command_id=command_id,
        )
    except PermissionDenied:
        form.add_error(None, "مجوز ایجاد محصول در این دسته‌بندی را ندارید.")
    except ValidationError:
        form.add_error(None, "درخواست ایجاد محصول معتبر نیست. شناسه درخواست را تغییر ندهید و دوباره تلاش کنید.")
    except (SignerUnavailable, SignerRejected, SignedCommandRejected, DatabaseError):
        form.add_error(None, "مسیر امن ایجاد محصول موقتاً در دسترس نیست. همین فرم را با همین شناسه دوباره ارسال کنید.")
    else:
        return render(
            request,
            "catalog/product_create_success.html",
            {"product": product, "category": category, "command_id": command_id},
        )

    return render(request, "catalog/product_create.html", {"form": form}, status=400)
