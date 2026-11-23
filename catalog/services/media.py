from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from catalog.models import (
    CatalogMediaUsage,
    ProductRevision,
    ProductModelRevision,
    ProductVariantRevision,
    VariantPackageRevision,
)
from catalog.services.authorization import has_catalog_permission
from catalog.services.audit import record_catalog_event
from media_assets.services import _ingest_image_asset as _ingest_catalog_image_asset, _review_media_asset_rights
from media_assets.models import MediaAsset, MediaDerivative


_OWNER_FIELDS = {
    ProductRevision: "product_revision",
    ProductModelRevision: "product_model_revision",
    ProductVariantRevision: "product_variant_revision",
    VariantPackageRevision: "variant_package_revision",
}


def _actor(actor):
    if (
        actor is None
        or not getattr(actor, "is_authenticated", False)
        or not getattr(actor, "is_active", False)
        or not getattr(actor, "pk", None)
    ):
        raise PermissionDenied("An active authenticated Catalog media manager is required.")
    return actor


@transaction.atomic
def add_catalog_media_usage(
    *,
    owner_revision,
    media_asset_id,
    media_derivative_id,
    usage_role,
    actor,
    position=1,
    is_primary=False,
    alt_text="",
    caption="",
):
    actor = _actor(actor)
    owner_field = _OWNER_FIELDS.get(type(owner_revision))
    if owner_field is None:
        raise ValidationError("Unsupported Catalog media owner revision.")
    revision_model = type(owner_revision)
    owner = revision_model.objects.select_for_update().get(pk=owner_revision.pk)
    if owner.status != "DRAFT":
        raise ValidationError("Media can only be attached to a draft Catalog revision.")
    if not has_catalog_permission(actor, "catalog.media_manage", obj=owner, lock=True):
        raise PermissionDenied("You do not have permission to manage Catalog media.")
    asset = MediaAsset.objects.select_for_update().get(pk=media_asset_id)
    derivative = MediaDerivative.objects.select_for_update().get(pk=media_derivative_id)
    if (
        asset.status != MediaAsset.Status.READY
        or asset.rights_status != MediaAsset.RightsStatus.APPROVED
        or asset.permitted_usage_scope not in (
            MediaAsset.UsageScope.CATALOG, MediaAsset.UsageScope.BOTH,
        )
    ):
        raise ValidationError("The asset is not approved for Catalog use.")
    if derivative.asset_id != asset.pk:
        raise ValidationError("The selected derivative does not belong to this asset.")
    usage = CatalogMediaUsage(
        **{owner_field: owner},
        media_asset=asset,
        media_derivative=derivative,
        usage_role=usage_role,
        position=position,
        is_primary=is_primary,
        alt_text=(alt_text or "").strip(),
        caption=(caption or "").strip(),
        created_by=actor,
    )
    usage.full_clean()
    usage.save()
    entity_field = owner_field.removesuffix("_revision")
    entity = getattr(owner, entity_field)
    record_catalog_event(
        actor=actor,
        action="CATALOG_MEDIA_USAGE_ADDED",
        entity=entity,
        revision=owner,
        event_type="catalog.media.usage_added.v1",
        payload={
            "usage_id": usage.pk,
            "asset_id": str(asset.pk),
            "derivative_id": str(derivative.pk),
            "usage_role": usage_role,
            "position": position,
            "is_primary": bool(is_primary),
        },
    )
    return usage


@transaction.atomic
def remove_catalog_media_usage(*, usage_id, actor):
    actor = _actor(actor)
    # Discover the owner FK without a lock, then follow the same
    # owner-revision -> permission Assignment -> usage-row order as attach and
    # publication. The database delete trigger also locks the owner revision.
    snapshot = CatalogMediaUsage.objects.get(pk=usage_id)
    owner_field = next(
        (
            field for field in _OWNER_FIELDS.values()
            if getattr(snapshot, f"{field}_id") is not None
        ),
        None,
    )
    if owner_field is None:
        raise ValidationError("Catalog media usage has no valid owner revision.")
    owner_model = next(
        model for model, field in _OWNER_FIELDS.items() if field == owner_field
    )
    owner_id = getattr(snapshot, f"{owner_field}_id")
    owner = owner_model.objects.select_for_update().get(pk=owner_id)
    if owner.status != "DRAFT":
        raise ValidationError("Published Catalog media usage is immutable.")
    if not has_catalog_permission(actor, "catalog.media_manage", obj=owner, lock=True):
        raise PermissionDenied("You do not have permission to manage Catalog media.")
    usage = CatalogMediaUsage.objects.select_for_update().get(pk=usage_id)
    if getattr(usage, f"{owner_field}_id") != owner.pk:
        raise ValidationError("Catalog media owner changed concurrently; retry the operation.")
    entity_field = _OWNER_FIELDS[type(owner)].removesuffix("_revision")
    entity = getattr(owner, entity_field)
    asset_id = str(usage.media_asset_id)
    derivative_id = str(usage.media_derivative_id)
    record_catalog_event(
        actor=actor,
        action="CATALOG_MEDIA_USAGE_REMOVED",
        entity=entity,
        revision=owner,
        event_type="catalog.media.usage_removed.v1",
        payload={"usage_id": usage.pk, "asset_id": asset_id, "derivative_id": derivative_id},
    )
    usage.delete()
    return usage



def ingest_catalog_image_asset(
    *,
    uploaded_file,
    actor,
    source_kind=MediaAsset.SourceKind.USER_UPLOAD,
    permitted_usage_scope=MediaAsset.UsageScope.CATALOG,
    rights_basis="",
    rights_evidence_reference="",
    attribution="",
):
    actor = _actor(actor)

    def authorize_ingestion(*, lock):
        can_edit = has_catalog_permission(actor, "catalog.edit_draft", obj=None, lock=lock)
        can_manage = has_catalog_permission(actor, "catalog.media_manage", obj=None, lock=lock)
        if not (can_edit or can_manage):
            raise PermissionDenied("Catalog Editor or Catalog Admin permission is required to upload Catalog media.")

    # Reject unauthorized uploads before image decoding, then re-check under
    # row locks inside the durable transaction to close the revocation race.
    authorize_ingestion(lock=False)

    return _ingest_catalog_image_asset(
        uploaded_file=uploaded_file,
        actor=actor,
        source_kind=source_kind,
        permitted_usage_scope=permitted_usage_scope,
        rights_basis=rights_basis,
        rights_evidence_reference=rights_evidence_reference,
        attribution=attribution,
        _preflight=lambda: authorize_ingestion(lock=True),
    )


@transaction.atomic
def review_catalog_media_asset_rights(
    *,
    asset_id,
    actor,
    approved,
    rights_basis,
    permitted_usage_scope,
    rights_evidence_reference="",
    attribution="",
    rejection_reason="",
):
    actor = _actor(actor)
    can_review = has_catalog_permission(actor, "catalog.review", obj=None, lock=True)
    can_manage = has_catalog_permission(actor, "catalog.media_manage", obj=None, lock=True)
    if not (can_review or can_manage):
        raise PermissionDenied("Catalog Reviewer or Catalog Admin permission is required for media rights review.")
    return _review_media_asset_rights(
        asset_id=asset_id,
        reviewer=actor,
        approved=approved,
        rights_basis=rights_basis,
        permitted_usage_scope=permitted_usage_scope,
        rights_evidence_reference=rights_evidence_reference,
        attribution=attribution,
        rejection_reason=rejection_reason,
    )
