from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files import File
from django.db import transaction

from accounts.validators import validate_iran_phone
from common.geo import lat_in_iran, lng_in_iran

from .models import Store, StoreCategory, StoreEditRequest


def _require_reviewer(actor):
    if (
        not actor
        or not actor.is_authenticated
        or not actor.is_active
        or not actor.is_staff
        or not actor.has_perm("stores.change_storeeditrequest")
    ):
        raise PermissionDenied(
            "You do not have permission to review store edit requests."
        )


def _as_decimal(value, field_name):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError({field_name: "Invalid numeric value."})

    if not result.is_finite():
        raise ValidationError({field_name: "Invalid numeric value."})

    return result


def _validate_and_normalize(changes, store):
    if not isinstance(changes, dict):
        raise ValidationError("Invalid edit request data.")

    allowed = {
        "name", "neighborhood", "address", "latitude", "longitude",
        "phone_number", "min_order_amount", "delivery_mode",
        "delivery_radius_km", "delivery_base_fee",
        "delivery_fee_per_km", "free_delivery_threshold",
        "categories", "primary_category", "remove_logo",
    }

    unknown = set(changes) - allowed
    if unknown:
        raise ValidationError("The request contains unsupported fields.")

    result = {}

    for name in (
        "name", "neighborhood", "address", "phone_number",
        "delivery_mode",
    ):
        if name in changes:
            field = Store._meta.get_field(name)
            result[name] = field.clean(changes[name], store)

    if "phone_number" in result:
        result["phone_number"] = validate_iran_phone(result["phone_number"])

    decimal_fields = (
        "latitude", "longitude", "min_order_amount",
        "delivery_radius_km", "delivery_base_fee",
        "delivery_fee_per_km", "free_delivery_threshold",
    )

    for name in decimal_fields:
        if name in changes:
            value = changes[name]
            if value in (None, ""):
                value = None
            else:
                value = _as_decimal(value, name)
            field = Store._meta.get_field(name)
            result[name] = field.clean(value, store)

    # Validate map coordinates as a pair and within Iran.
    latitude = result.get("latitude", store.latitude)
    longitude = result.get("longitude", store.longitude)

    if latitude is None or longitude is None:
        raise ValidationError("A valid map location is required.")

    latitude = _as_decimal(latitude, "latitude")
    longitude = _as_decimal(longitude, "longitude")

    if not lat_in_iran(latitude):
        raise ValidationError({"latitude": "Latitude is outside the permitted range."})

    if not lng_in_iran(longitude):
        raise ValidationError({"longitude": "Longitude is outside the permitted range."})

    mode = result.get("delivery_mode", store.delivery_mode)
    base_fee = result.get("delivery_base_fee", store.delivery_base_fee)
    per_km = result.get("delivery_fee_per_km", store.delivery_fee_per_km)

    base_fee = base_fee or Decimal("0")
    per_km = per_km or Decimal("0")

    if mode == Store.DELIVERY_FREE:
        # Free delivery must clear all legacy paid-delivery values,
        # even when the request only changes delivery_mode.
        result["delivery_base_fee"] = Decimal("0")
        result["delivery_fee_per_km"] = Decimal("0")
        result["free_delivery_threshold"] = None

    elif mode == Store.DELIVERY_PAID:
        if base_fee <= 0 and per_km <= 0:
            raise ValidationError(
                "Paid delivery requires a base fee or a per-kilometer fee."
            )

    else:
        raise ValidationError({"delivery_mode": "Invalid delivery mode."})

    # Categories: at most four, with a valid primary category.
    if "categories" in changes:
        raw_ids = changes["categories"]
        if not isinstance(raw_ids, list):
            raise ValidationError({"categories": "Invalid category selection."})

        try:
            category_ids = {int(value) for value in raw_ids}
        except (TypeError, ValueError):
            raise ValidationError({"categories": "Invalid category selection."})

        if len(category_ids) > 4:
            raise ValidationError({"categories": "At most four categories are allowed."})

        existing_ids = set(store.categories.values_list("pk", flat=True))
        categories = list(StoreCategory.objects.filter(pk__in=category_ids))

        if len(categories) != len(category_ids):
            raise ValidationError({"categories": "One or more categories do not exist."})

        # Inactive categories may remain selected if they were already on the store.
        invalid_inactive = [
            category.pk for category in categories
            if not category.is_active and category.pk not in existing_ids
        ]
        if invalid_inactive:
            raise ValidationError(
                {"categories": "Inactive categories cannot be newly selected."}
            )

        if not category_ids:
            raise ValidationError({"categories": "At least one category is required."})

        result["categories"] = category_ids

    if "primary_category" in changes:
        raw_primary = changes["primary_category"]
        if raw_primary in (None, ""):
            primary_id = None
        else:
            try:
                primary_id = int(raw_primary)
            except (TypeError, ValueError):
                raise ValidationError({"primary_category": "Invalid primary category."})

        selected_ids = result.get(
            "categories",
            set(store.categories.values_list("pk", flat=True)),
        )

        if primary_id is None or primary_id not in selected_ids:
            raise ValidationError(
                {"primary_category": "The primary category must be selected."
                 }
            )

        result["primary_category"] = StoreCategory.objects.get(pk=primary_id)

    elif "categories" in changes:
        current_primary_id = store.primary_category_id
        if current_primary_id not in result["categories"]:
            raise ValidationError(
                {"primary_category": "Select a primary category for the new selection."}
            )

    if "remove_logo" in changes and not isinstance(changes["remove_logo"], bool):
        raise ValidationError({"logo": "Invalid logo operation."})

    return result


def review_store_edit_request(*, actor, request_id, decision, rejection_reason=""):
    _require_reviewer(actor)

    if decision not in ("approve", "reject"):
        raise ValidationError("Invalid review decision.")

    created_logo_name = None

    try:
        with transaction.atomic():
            edit_request = (
                StoreEditRequest.objects
                .select_for_update()
                .select_related("store", "submitted_by")
                .get(pk=request_id)
            )

            if edit_request.status != StoreEditRequest.Status.PENDING:
                raise ValidationError("This request has already been reviewed.")

            store = Store.objects.select_for_update().get(pk=edit_request.store_id)

            if decision == "reject":
                reason = (rejection_reason or "").strip()
                if not reason:
                    raise ValidationError(
                        {"rejection_reason": "A reason is required when rejecting a request."}
                    )

                edit_request.status = StoreEditRequest.Status.REJECTED
                edit_request.rejection_reason = reason
                edit_request.reviewed_by = actor
                edit_request.reviewed_at = django_timezone_now()
                edit_request.save(
                    update_fields=[
                        "status", "rejection_reason", "reviewed_by", "reviewed_at"
                    ]
                )

                pending_file = edit_request.pending_logo
                if pending_file:
                    storage = pending_file.storage
                    pending_name = pending_file.name
                    transaction.on_commit(
                        lambda: storage.delete(pending_name), robust=True
                    )

                edit_request.pending_logo = None
                edit_request.save(update_fields=["pending_logo"])
                return edit_request

            normalized = _validate_and_normalize(edit_request.changes, store)

            old_logo_name = store.logo.name if store.logo else None
            changed_model_fields = []

            for name, value in normalized.items():
                if name in ("categories", "primary_category"):
                    continue
                if name == "remove_logo":
                    continue
                setattr(store, name, value)
                changed_model_fields.append(name)

            if "categories" in normalized:
                store.categories.set(normalized["categories"])

            if "primary_category" in normalized:
                store.primary_category = normalized["primary_category"]
                changed_model_fields.append("primary_category")

            if edit_request.pending_logo:
                pending = edit_request.pending_logo
                pending_storage = pending.storage
                pending_name = pending.name

                pending.open("rb")
                try:
                    store.logo.save(
                        Path(pending.name).name,
                        File(pending),
                        save=False,
                    )
                finally:
                    pending.close()

                created_logo_name = store.logo.name
                changed_model_fields.append("logo")

                transaction.on_commit(
                    lambda: pending_storage.delete(pending_name), robust=True
                )

            elif normalized.get("remove_logo"):
                store.logo = ""
                changed_model_fields.append("logo")

            if changed_model_fields:
                store.save(update_fields=list(dict.fromkeys(changed_model_fields)))

            edit_request.status = StoreEditRequest.Status.APPROVED
            edit_request.reviewed_by = actor
            edit_request.reviewed_at = django_timezone_now()
            edit_request.rejection_reason = ""
            edit_request.pending_logo = None
            edit_request.save(
                update_fields=[
                    "status", "reviewed_by", "reviewed_at",
                    "rejection_reason", "pending_logo",
                ]
            )

            new_logo_name = store.logo.name if store.logo else None
            if old_logo_name and old_logo_name != new_logo_name:
                storage = store.logo.storage
                transaction.on_commit(
                    lambda: storage.delete(old_logo_name), robust=True
                )

            return edit_request

    except Exception:
        # If the database transaction fails, remove any newly copied logo.
        if created_logo_name:
            try:
                Store._meta.get_field("logo").storage.delete(created_logo_name)
            except Exception:
                pass
        raise


def django_timezone_now():
    from django.utils import timezone
    return timezone.now()
