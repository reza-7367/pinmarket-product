"""Catalog Product identity entry point with durable server-side retry intents."""
from __future__ import annotations

import uuid

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from catalog.forms import CatalogProductCreateForm
from catalog.security.signer_client import SignerRejected, SignerUnavailable
from catalog.services.revisions import create_product
from catalog.services.signed_product_create import SignedCommandRejected

_SESSION_INTENTS_KEY = "catalog_product_create_intents"
_SESSION_CURRENT_KEY = "catalog_product_create_current"


def _new_form_intent(request):
    command_id = uuid.uuid4()
    intents = request.session.get(_SESSION_INTENTS_KEY, {})
    intents[str(command_id)] = {"actor_id": request.user.pk, "category_id": None}
    request.session[_SESSION_INTENTS_KEY] = intents
    request.session[_SESSION_CURRENT_KEY] = str(command_id)
    request.session.save()
    return command_id, None


def _form_for_intent(request):
    intents = request.session.get(_SESSION_INTENTS_KEY, {})
    requested_id = request.GET.get("intent")
    if requested_id:
        intent = intents.get(requested_id)
        if not isinstance(intent, dict) or intent.get("actor_id") != request.user.pk:
            return None
        command_id = uuid.UUID(requested_id)
        request.session[_SESSION_CURRENT_KEY] = requested_id
        request.session.save()
    elif request.GET.get("new") == "1":
        command_id, intent = _new_form_intent(request)
    else:
        current_id = request.session.get(_SESSION_CURRENT_KEY)
        intent = intents.get(current_id) if current_id else None
        if not isinstance(intent, dict) or intent.get("actor_id") != request.user.pk:
            command_id, intent = _new_form_intent(request)
        else:
            command_id = uuid.UUID(current_id)

    initial = {"command_id": command_id}
    if intent and intent.get("category_id") is not None:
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
        form = _form_for_intent(request)
        if form is None:
            return HttpResponseBadRequest("شناسه فرم معتبر نیست یا به این نشست تعلق ندارد.")
        return render(request, "catalog/product_create.html", {"form": form})

    form = CatalogProductCreateForm(request.POST)
    if not form.is_valid():
        return render(request, "catalog/product_create.html", {"form": form}, status=400)

    command_id = form.cleaned_data["command_id"]
    category = form.cleaned_data["category"]
    intents = request.session.get(_SESSION_INTENTS_KEY, {})
    intent = intents.get(str(command_id))

    if not isinstance(intent, dict) or intent.get("actor_id") != request.user.pk:
        form.add_error(None, "درخواست ایجاد محصول معتبر یا متعلق به این نشست نیست. فرم تازه‌ای باز کنید.")
        return render(request, "catalog/product_create.html", {"form": form}, status=400)

    bound_category_id = intent.get("category_id")
    if bound_category_id is not None and bound_category_id != category.pk:
        form.add_error(None, "شناسه درخواست قبلاً به دسته‌بندی دیگری متصل شده است؛ برای تغییر دسته، فرم تازه‌ای باز کنید.")
        return render(request, "catalog/product_create.html", {"form": form}, status=409)

    if bound_category_id is None:
        intent["category_id"] = category.pk
        intents[str(command_id)] = intent
        request.session[_SESSION_INTENTS_KEY] = intents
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
