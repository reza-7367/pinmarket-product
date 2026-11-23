from django.core.exceptions import ValidationError
from django.db import transaction

from catalog.models import (
    Product, ProductModel, ProductVariant,
    ProductRevision, ProductModelRevision, ProductVariantRevision,
    ProductRelationship, ProductRelationshipRevision,
)
from catalog.services.revisions import _actor_or_none, _next_revision_number
from catalog.services.lifecycle import require_identity_set_effectively_active
from catalog.services.authorization import require_catalog_permission, require_catalog_permissions


_ENDPOINTS = {
    "PRODUCT": (Product, ProductRevision, "product"),
    "MODEL": (ProductModel, ProductModelRevision, "product_model"),
    "VARIANT": (ProductVariant, ProductVariantRevision, "product_variant"),
}


def _resolve_endpoint(*, level, identity_id, revision_id):
    if level not in _ENDPOINTS:
        raise ValidationError({"level": "سطح سر رابطه معتبر نیست."})
    identity_model, revision_model, owner_field = _ENDPOINTS[level]
    identity = identity_model.objects.get(pk=identity_id)
    revision = revision_model.objects.get(pk=revision_id)
    if getattr(revision, f"{owner_field}_id") != identity.pk:
        raise ValidationError("نسخه دقیق انتخاب‌شده متعلق به هویت سر رابطه نیست.")
    return identity, revision


@transaction.atomic
def create_product_relationship_revision(
    *,
    relationship_type,
    source_level,
    source_identity_id,
    source_revision_id,
    target_level,
    target_identity_id,
    target_revision_id,
    actor=None,
    relationship_id=None,
    rationale="",
):
    """Create a draft relationship revision pinned to two typed identity/revision pairs."""
    if relationship_type not in ProductRelationshipRevision.Type.values:
        raise ValidationError({"relationship_type": "نوع رابطه معتبر نیست."})
    actor = _actor_or_none(actor)
    source_identity, source_revision = _resolve_endpoint(
        level=source_level, identity_id=source_identity_id, revision_id=source_revision_id,
    )
    target_identity, target_revision = _resolve_endpoint(
        level=target_level, identity_id=target_identity_id, revision_id=target_revision_id,
    )
    # Unlocked preflight only: final authorization is repeated after the
    # endpoint and existing relationship identity locks, avoiding an
    # Assignment -> Revision/Identity inversion with publication and Scope create.
    actor = require_catalog_permission(actor, "catalog.edit_draft", obj=source_revision, lock=False)
    actor = require_catalog_permission(actor, "catalog.edit_draft", obj=target_revision, lock=False)
    # Lock endpoint revisions in exactly the same key order as publication:
    # (typed level, identity PK, revision PK). Revision PK order alone is not
    # equivalent because revision IDs need not follow identity creation order.
    revision_specs = sorted({
        (_ENDPOINTS[source_level][2], source_identity.pk, source_revision.pk, source_level, _ENDPOINTS[source_level][1]),
        (_ENDPOINTS[target_level][2], target_identity.pk, target_revision.pk, target_level, _ENDPOINTS[target_level][1]),
    }, key=lambda item: (item[0], item[1], item[2]))
    locked_revisions = {}
    for endpoint_level, identity_pk, revision_pk, level, revision_model in revision_specs:
        locked_revisions[(level, revision_pk)] = revision_model.objects.select_for_update().get(pk=revision_pk)
    source_revision = locked_revisions[(source_level, source_revision.pk)]
    target_revision = locked_revisions[(target_level, target_revision.pk)]

    identity_specs = sorted({
        (source_level, source_identity.pk, _ENDPOINTS[source_level][0]),
        (target_level, target_identity.pk, _ENDPOINTS[target_level][0]),
    }, key=lambda item: ({"PRODUCT": 1, "MODEL": 2, "VARIANT": 3}[item[0]], item[1]))
    identity_objects = [
        identity_model.objects.get(pk=identity_pk)
        for level, identity_pk, identity_model in identity_specs
    ]
    locked_identities = require_identity_set_effectively_active(identity_objects)
    identity_key_by_level = {
        "PRODUCT": "product",
        "MODEL": "product_model",
        "VARIANT": "product_variant",
    }
    source_identity = locked_identities[(identity_key_by_level[source_level], source_identity.pk)]
    target_identity = locked_identities[(identity_key_by_level[target_level], target_identity.pk)]
    if (source_level, source_identity.pk) == (target_level, target_identity.pk):
        raise ValidationError("رابطه نمی‌تواند به همان هویت خودش اشاره کند.")

    symmetric = relationship_type in {
        ProductRelationshipRevision.Type.COMPATIBLE_WITH,
        ProductRelationshipRevision.Type.SIMILAR_TO,
        ProductRelationshipRevision.Type.RELATED_TO,
    }
    if symmetric and (source_level, source_identity.pk) > (target_level, target_identity.pk):
        source_level, target_level = target_level, source_level
        source_identity, target_identity = target_identity, source_identity
        source_revision, target_revision = target_revision, source_revision

    if relationship_id is None:
        # No pre-existing relationship identity exists to lock. Revalidate all
        # endpoint permissions together after endpoint locks, with Assignment
        # candidates acquired once in global PK order.
        require_catalog_permissions(actor, [
            ("catalog.edit_draft", source_revision),
            ("catalog.edit_draft", target_revision),
        ])
        relationship = ProductRelationship.objects.create(created_by=actor)
    else:
        relationship = ProductRelationship.objects.select_for_update().get(pk=relationship_id)
        # Existing relationship edits follow identity -> Assignment ordering,
        # matching ENTITY Scope creation for ProductRelationship. Lock all
        # permission candidates together so source/target order cannot invert
        # Assignment acquisition.
        require_catalog_permissions(actor, [
            ("catalog.edit_draft", source_revision),
            ("catalog.edit_draft", target_revision),
        ])

    revision = ProductRelationshipRevision(
        relationship=relationship,
        relationship_type=relationship_type,
        revision_number=_next_revision_number(relationship.revisions.all()),
        created_by=actor,
        rationale=(rationale or "").strip(),
    )
    for prefix, level, identity, endpoint_revision in (
        ("source", source_level, source_identity, source_revision),
        ("target", target_level, target_identity, target_revision),
    ):
        field = _ENDPOINTS[level][2]
        prefixed_field = f"{prefix}_{field}"
        setattr(revision, prefixed_field, identity)
        setattr(revision, f"{prefixed_field}_revision", endpoint_revision)
    revision.full_clean()
    revision.save()
    return revision
