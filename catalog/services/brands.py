from unicodedata import normalize

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max

from catalog.services.authorization import require_catalog_permission

from catalog.models import Brand, BrandAlias, BrandRevision


def normalize_brand_alias(value):
    if not isinstance(value, str):
        raise ValidationError({"alias": "نام مستعار باید متن باشد."})
    normalized = " ".join(normalize("NFKC", value).casefold().split())
    if not normalized:
        raise ValidationError({"alias": "نام مستعار برند الزامی است."})
    if len(normalized) > 200:
        raise ValidationError({"alias": "نام مستعار پس از نرمال‌سازی بیش از حد مجاز است."})
    return normalized


def _actor_or_none(actor):
    return actor if actor is not None and getattr(actor, "is_authenticated", False) else None


@transaction.atomic
def create_brand(*, actor=None):
    actor = require_catalog_permission(actor, "catalog.edit_draft")
    return Brand.objects.create(created_by=actor)


@transaction.atomic
def create_brand_revision(*, brand_id, canonical_name, description="", website_url="", actor=None):
    brand = Brand.objects.select_for_update().get(pk=brand_id)
    actor = require_catalog_permission(actor, "catalog.edit_draft", obj=brand)
    revision_number = (brand.revisions.aggregate(value=Max("revision_number"))["value"] or 0) + 1
    revision = BrandRevision(
        brand=brand,
        revision_number=revision_number,
        canonical_name=(canonical_name or "").strip(),
        description=description,
        website_url=(website_url or "").strip(),
        created_by=_actor_or_none(actor),
    )
    revision.full_clean()
    revision.save()
    return revision


@transaction.atomic
def create_brand_alias(*, brand_id, alias, namespace=BrandAlias.Namespace.GLOBAL, actor=None):
    brand = Brand.objects.select_for_update().get(pk=brand_id)
    actor = require_catalog_permission(actor, "catalog.edit_draft", obj=brand)
    normalized = normalize_brand_alias(alias)
    item = BrandAlias(
        brand=brand,
        alias=alias.strip(),
        namespace=namespace,
        normalized_alias=normalized,
        created_by=_actor_or_none(actor),
    )
    item.full_clean()
    item.save()
    return item
