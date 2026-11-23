from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from catalog.models import (
    AttributeChoice,
    AttributeChoiceRevision,
    AttributeDefinition,
    AttributeDefinitionRevision,
    Brand,
    BrandRevision,
    CatalogPublicationGroup,
    CatalogPublicationGroupMember,
    CatalogReviewRequest,
    Category,
    CategoryRevision,
    ProductModelRevision,
    ProductRevision,
    Product, ProductModel, ProductVariant,
    ProductVariantRevision,
    ProductRelationship,
    ProductRelationshipRevision,
    VariantPackage,
    VariantPackageRevision,
)
from catalog.services.authorization import has_catalog_permission, require_catalog_permissions
from catalog.services.audit import record_catalog_event
from catalog.services.lifecycle import require_identity_set_effectively_active


_REVISION_TARGETS = {
    "categoryrevision": ("category_revision", CategoryRevision),
    "productrevision": ("product_revision", ProductRevision),
    "productmodelrevision": ("product_model_revision", ProductModelRevision),
    "productvariantrevision": ("product_variant_revision", ProductVariantRevision),
    "attributedefinitionrevision": ("attribute_definition_revision", AttributeDefinitionRevision),
    "attributechoicerevision": ("attribute_choice_revision", AttributeChoiceRevision),
    "brandrevision": ("brand_revision", BrandRevision),
    "variantpackagerevision": ("variant_package_revision", VariantPackageRevision),
    "productrelationshiprevision": ("product_relationship_revision", ProductRelationshipRevision),
}

# Parent/dependent revisions are deliberately published first.
_PUBLICATION_PRIORITY = {
    CategoryRevision: 10,
    AttributeDefinitionRevision: 20,
    AttributeChoiceRevision: 30,
    BrandRevision: 40,
    ProductRevision: 50,
    ProductModelRevision: 60,
    ProductVariantRevision: 70,
    VariantPackageRevision: 80,
    ProductRelationshipRevision: 90,
}


def _actor(actor):
    if actor is None or not getattr(actor, "is_authenticated", False) or not getattr(actor, "is_active", False) or not actor.pk:
        raise PermissionDenied("کاربر فعال و احراز هویت‌شده لازم است.")
    return actor


def _request_revision(request):
    for field, revision_class in _REVISION_TARGETS.values():
        revision = getattr(request, field, None)
        if revision is not None:
            return revision, revision_class
    raise ValidationError("درخواست بازبینی فاقد نسخه هدف معتبر است.")


def _revision_key(revision):
    return (revision._meta.model_name, revision.pk)


def _member_revision_keys(requests):
    return {_revision_key(_request_revision(request)[0]) for request in requests}


def _require_permission(actor, revision):
    if not has_catalog_permission(actor, "catalog.publish", obj=revision, lock=True):
        raise PermissionDenied("مجوز انتشار این نسخه را ندارید.")


def _validate_dependencies(requests):
    revisions = [_request_revision(request)[0] for request in requests]
    keys = {_revision_key(revision) for revision in revisions}

    product_revisions = {r.pk: r for r in revisions if isinstance(r, ProductRevision)}
    model_revisions = {r.pk: r for r in revisions if isinstance(r, ProductModelRevision)}
    variant_revisions = {r.pk: r for r in revisions if isinstance(r, ProductVariantRevision)}

    identity_objects = []
    owner_identity_specs = {}
    for revision in revisions:
        if isinstance(revision, ProductRevision):
            identity_objects.append(revision.product)
        elif isinstance(revision, ProductModelRevision):
            identity_objects.append(revision.product_model)
        elif isinstance(revision, ProductVariantRevision):
            identity_objects.append(revision.product_variant)
        elif isinstance(revision, AttributeDefinitionRevision):
            owner_identity_specs[(10, revision.attribute_definition_id)] = (
                AttributeDefinition, "attribute_definition",
            )
        elif isinstance(revision, AttributeChoiceRevision):
            owner_identity_specs[(20, revision.attribute_choice_id)] = (
                AttributeChoice, "attribute_choice",
            )
        elif isinstance(revision, BrandRevision):
            owner_identity_specs[(30, revision.brand_id)] = (Brand, "brand")
        elif isinstance(revision, VariantPackageRevision):
            owner_identity_specs[(40, revision.variant_package_id)] = (
                VariantPackage, "variant_package",
            )
            # Package publication shares the Product-family identity chain
            # with package-revision creation and Product lifecycle operations.
            identity_objects.append(revision.variant_package.product_variant)
        elif isinstance(revision, ProductRelationshipRevision):
            owner_identity_specs[(50, revision.relationship_id)] = (
                ProductRelationship, "relationship",
            )

    for revision in revisions:
        if isinstance(revision, CategoryRevision) and revision.parent_revision_id:
            parent = revision.parent_revision
            if parent.status != "PUBLISHED" and _revision_key(parent) not in keys:
                raise ValidationError("نسخه والد دسته‌بندی باید منتشرشده یا عضو همین گروه انتشار باشد.")

        if isinstance(revision, ProductRevision):
            category = revision.category_revision
            if category.status != "PUBLISHED" and _revision_key(category) not in keys:
                raise ValidationError("نسخه دقیق دسته‌بندی محصول باید منتشرشده یا عضو همین گروه انتشار باشد.")
            if revision.brand_revision_id:
                brand = revision.brand_revision
                if brand.status != "PUBLISHED" and _revision_key(brand) not in keys:
                    raise ValidationError("نسخه دقیق برند محصول باید منتشرشده یا عضو همین گروه انتشار باشد.")

        if isinstance(revision, ProductModelRevision):
            if revision.product_revision.status != "PUBLISHED" and _revision_key(revision.product_revision) not in keys:
                raise ValidationError("نسخه دقیق محصول والد مدل باید عضو همین گروه یا از قبل منتشرشده باشد.")

        if isinstance(revision, ProductVariantRevision):
            if revision.product_revision.status != "PUBLISHED" and _revision_key(revision.product_revision) not in keys:
                raise ValidationError("نسخه دقیق محصول والد گونه باید عضو همین گروه یا از قبل منتشرشده باشد.")
            if revision.product_model_revision_id:
                model = revision.product_model_revision
                if model.status != "PUBLISHED" and _revision_key(model) not in keys:
                    raise ValidationError("نسخه دقیق مدل والد گونه باید عضو همین گروه یا از قبل منتشرشده باشد.")
                if _revision_key(model) not in keys and model.product_revision_id != revision.product_revision_id:
                    raise ValidationError("نسخه مدل و گونه باید به همان نسخه محصول والد متصل باشند.")

        if isinstance(revision, VariantPackageRevision):
            variant = revision.product_variant_revision
            if variant.status != "PUBLISHED" and _revision_key(variant) not in keys:
                raise ValidationError("نسخه دقیق گونه والد بسته باید عضو همین گروه یا از قبل منتشرشده باشد.")
            if not revision.package_type.is_active:
                raise ValidationError("نوع بسته‌بندی غیرفعال قابل انتشار نیست.")

    # Relationship endpoints are exact revision pins. Draft endpoints must be
    # members of this same atomic publication group; published endpoints must
    # still be the current published revision of their identity.
    relationship_revisions = [r for r in revisions if isinstance(r, ProductRelationshipRevision)]
    endpoint_specs = {}
    identity_specs = {}
    for relationship_revision in relationship_revisions:
        for prefix in ("source", "target"):
            endpoint = None
            for level, field in (
                ("product", "product"),
                ("product_model", "product_model"),
                ("product_variant", "product_variant"),
            ):
                identity_id = getattr(relationship_revision, f"{prefix}_{field}_id")
                revision_id = getattr(relationship_revision, f"{prefix}_{field}_revision_id")
                if identity_id is not None:
                    endpoint = (level, field, identity_id, revision_id)
                    break
            if endpoint is None:
                raise ValidationError("سر رابطه باید هویت و نسخه دقیق معتبر داشته باشد.")
            level, field, identity_id, revision_id = endpoint
            identity_model = {"product": Product, "product_model": ProductModel, "product_variant": ProductVariant}[field]
            revision_class = {"product": ProductRevision, "product_model": ProductModelRevision, "product_variant": ProductVariantRevision}[field]
            endpoint_specs[(level, identity_id, revision_id)] = (field, identity_model, revision_class)
            identity_specs[(level, identity_id)] = identity_model

    # Match the existing Catalog publication lock order: every distinct revision
    # row first, then every identity row, each in a stable order. Category parent
    # edges add their parent Category identity to this second phase so publishing
    # a child cannot race a transfer's leaf check on that parent identity.
    locked_revisions = {}
    for level, identity_id, revision_id in sorted(endpoint_specs):
        field, identity_model, revision_class = endpoint_specs[(level, identity_id, revision_id)]
        locked_revisions[(level, revision_id)] = revision_class.objects.select_for_update().get(pk=revision_id)

    for key in sorted(identity_specs):
        identity_model = identity_specs[key]
        identity_objects.append(identity_model.objects.get(pk=key[1]))

    # First lock Product -> Model -> Variant identities and relationship
    # endpoint identities. Then lock every non-product revision owner in a
    # stable model-rank/PK order, all before any publish-permission Assignment.
    locked_identities = require_identity_set_effectively_active(identity_objects)
    locked_owner_identities = {}
    for (owner_key, (owner_model, owner_field)) in sorted(owner_identity_specs.items()):
        owner_id = owner_key[1]
        owner = owner_model.objects.select_for_update().get(pk=owner_id)
        locked_owner_identities[(owner_field, owner_id)] = owner
    for revision in revisions:
        for owner_field in (
            "attribute_definition", "attribute_choice", "brand",
            "variant_package", "relationship",
        ):
            owner_id = getattr(revision, f"{owner_field}_id", None)
            if owner_id is not None and (owner_field, owner_id) in locked_owner_identities:
                if locked_owner_identities[(owner_field, owner_id)].pk != owner_id:
                    raise ValidationError("هویت مالک نسخه در زمان انتشار تغییر کرده است.")

    for (level, identity_id, revision_id), (field, identity_model, revision_class) in endpoint_specs.items():
        identity = locked_identities[(level, identity_id)]
        endpoint_revision = locked_revisions[(level, revision_id)]
        if getattr(endpoint_revision, f"{field}_id") != identity.pk:
            raise ValidationError("نسخه دقیق سر رابطه متعلق به هویت ثبت‌شده نیست.")
        endpoint_key = _revision_key(endpoint_revision)
        if endpoint_revision.status == "DRAFT":
            if endpoint_key not in keys:
                raise ValidationError("نسخه پیش‌نویس هر سر رابطه باید در همان گروه انتشار قرار داشته باشد.")
        elif endpoint_revision.status == "PUBLISHED":
            if identity.current_published_revision_id != endpoint_revision.pk:
                raise ValidationError("نسخه منتشرشده سر رابطه دیگر نسخه جاری هویت نیست.")
        else:
            raise ValidationError("وضعیت نسخه سر رابطه معتبر نیست.")

    # Relationship revisions are ordered after their Product / Model / Variant endpoints.
    # Product / model / variant families are atomic: every draft dependent revision
    # pinned to a revision being published must travel with it.
    for product in product_revisions.values():
        for dependent in ProductModelRevision.objects.filter(
            product_revision_id=product.pk, status="DRAFT"
        ):
            if _revision_key(dependent) not in keys:
                raise ValidationError("تمام نسخه‌های پیش‌نویس مدل وابسته به نسخه محصول باید در همان گروه منتشر شوند.")
        for dependent in ProductVariantRevision.objects.filter(
            product_revision_id=product.pk, status="DRAFT"
        ):
            if _revision_key(dependent) not in keys:
                raise ValidationError("تمام نسخه‌های پیش‌نویس گونه وابسته به نسخه محصول باید در همان گروه منتشر شوند.")

    for model in model_revisions.values():
        for dependent in ProductVariantRevision.objects.filter(
            product_model_revision_id=model.pk, status="DRAFT"
        ):
            if _revision_key(dependent) not in keys:
                raise ValidationError("تمام نسخه‌های پیش‌نویس گونه وابسته به نسخه مدل باید در همان گروه منتشر شوند.")


def _ordered_revisions(requests):
    revisions = [_request_revision(request)[0] for request in requests]
    remaining = {_revision_key(revision): revision for revision in revisions}
    ordered = []

    while remaining:
        progressed = False
        for key, revision in sorted(
            remaining.items(),
            key=lambda item: (_PUBLICATION_PRIORITY[type(item[1])], item[1].pk),
        ):
            if isinstance(revision, CategoryRevision) and revision.parent_revision_id:
                parent_key = _revision_key(revision.parent_revision)
                if parent_key in remaining:
                    continue
            if isinstance(revision, ProductModelRevision):
                parent_key = _revision_key(revision.product_revision)
                if parent_key in remaining:
                    continue
            if isinstance(revision, ProductVariantRevision):
                parent_key = _revision_key(revision.product_revision)
                if parent_key in remaining:
                    continue
                if revision.product_model_revision_id:
                    model_key = _revision_key(revision.product_model_revision)
                    if model_key in remaining:
                        continue
            if isinstance(revision, VariantPackageRevision):
                variant_key = _revision_key(revision.product_variant_revision)
                if variant_key in remaining:
                    continue
            ordered.append(revision)
            del remaining[key]
            progressed = True
            break
        if not progressed:
            raise ValidationError("وابستگی نسخه‌های گروه انتشار چرخه‌ای یا ناسازگار است.")
    return ordered


@transaction.atomic
def create_catalog_publication_group(*, actor, review_request_ids):
    actor = _actor(actor)
    request_ids = list(dict.fromkeys(review_request_ids or []))
    if not request_ids:
        raise ValidationError("گروه انتشار باید دست‌کم یک درخواست بازبینی داشته باشد.")

    requests = list(
        CatalogReviewRequest.objects.select_for_update()
        .filter(pk__in=request_ids)
        .order_by("pk")
    )
    if len(requests) != len(request_ids):
        raise ValidationError("یکی از درخواست‌های بازبینی پیدا نشد.")

    for request in requests:
        if request.action != CatalogReviewRequest.Action.PUBLISH:
            raise ValidationError("فقط درخواست‌های انتشار می‌توانند عضو گروه انتشار باشند.")
        if request.status != CatalogReviewRequest.Status.APPROVED:
            raise ValidationError("همه درخواست‌های عضو گروه باید قبلاً تأیید شده باشند.")
        revision, _ = _request_revision(request)
        if revision.status != "DRAFT":
            raise ValidationError("نسخه هدف همه درخواست‌ها باید هنوز پیش‌نویس باشد.")

    if CatalogPublicationGroupMember.objects.filter(review_request_id__in=request_ids).exists():
        raise ValidationError("هر درخواست تأییدشده فقط می‌تواند عضو یک گروه انتشار باشد.")

    # Lock dependent Catalog identities before role assignments. Lifecycle
    # submission uses identity -> role-assignment ordering; checking publish
    # permission first would invert that order and permit a deadlock.
    # Lock Category hierarchy identities after all member revision rows and
    # before dependency validation can lock Product/Model/Variant identities.
    # This preserves the global Category -> Product identity order used by a
    # future category transfer, including publication groups with relationships.
    category_identity_ids = set()
    for request in requests:
        revision, _ = _request_revision(request)
        if isinstance(revision, CategoryRevision):
            category_identity_ids.add(revision.category_id)
            if revision.parent_revision_id:
                category_identity_ids.add(revision.parent_revision.category_id)
    if category_identity_ids:
        locked_category_ids = list(
            Category.objects.select_for_update()
            .filter(pk__in=category_identity_ids)
            .order_by("pk")
            .values_list("pk", flat=True)
        )
        if set(locked_category_ids) != category_identity_ids:
            raise ValidationError("هویت یکی از دسته‌بندی‌های وابسته برای انتشار معتبر نیست.")

    _validate_dependencies(requests)
    permission_checks = [
        ("catalog.publish", _request_revision(request)[0])
        for request in requests
    ]
    require_catalog_permissions(actor, permission_checks)

    group = CatalogPublicationGroup.objects.create(created_by=actor)
    CatalogPublicationGroupMember.objects.bulk_create([
        CatalogPublicationGroupMember(group=group, review_request=request, position=position)
        for position, request in enumerate(requests, start=1)
    ])
    record_catalog_event(
        actor=actor,
        action="PUBLICATION_GROUP_CREATED",
        entity=group,
        event_type="catalog.publication_group.created.v1",
        payload={
            "group_id": group.pk,
            "group_public_id": str(group.public_id),
            "review_request_ids": [request.pk for request in requests],
        },
    )
    return group


@transaction.atomic
def publish_catalog_publication_group(*, group_id, actor):
    actor = _actor(actor)

    group = CatalogPublicationGroup.objects.select_for_update().get(pk=group_id)
    if group.status != CatalogPublicationGroup.Status.DRAFT:
        raise ValidationError("فقط گروه انتشار پیش‌نویس قابل انتشار است.")

    # Lock membership and request rows in stable PK order. Presentation
    # position is preserved separately and must not determine database locks.
    members = list(
        CatalogPublicationGroupMember.objects.select_for_update()
        .filter(group_id=group.pk)
        .order_by("pk")
    )
    if not members:
        raise ValidationError("گروه انتشار فاقد عضو است.")

    request_ids = [member.review_request_id for member in members]
    locked_requests = list(
        CatalogReviewRequest.objects.select_for_update()
        .filter(pk__in=request_ids)
        .order_by("pk")
    )
    requests_by_id = {request.pk: request for request in locked_requests}
    if set(requests_by_id) != set(request_ids):
        raise ValidationError("یکی از درخواست‌های گروه انتشار دیگر در دسترس نیست.")

    # Revision rows are locked by the same closed model-priority/PK order used
    # by publication, independent of member position or request input order.
    revision_specs = []
    for request in locked_requests:
        if request.status != CatalogReviewRequest.Status.APPROVED:
            raise ValidationError("همه درخواست‌های گروه باید در لحظه انتشار همچنان تأییدشده باشند.")
        if request.action != CatalogReviewRequest.Action.PUBLISH:
            raise ValidationError("عضو گروه انتشار باید از نوع PUBLISH باشد.")
        revision, revision_class = _request_revision(request)
        field = next(
            field for field, model in _REVISION_TARGETS.values()
            if model is revision_class
        )
        revision_specs.append(
            (_PUBLICATION_PRIORITY[revision_class], revision.pk, request.pk, field, revision_class)
        )

    for _, revision_id, request_id, field, revision_class in sorted(revision_specs):
        revision = revision_class.objects.select_for_update().get(pk=revision_id)
        if revision.status != "DRAFT":
            raise ValidationError("نسخه هدف باید در لحظه انتشار همچنان پیش‌نویس باشد.")
        setattr(requests_by_id[request_id], field, revision)

    requests = [
        requests_by_id[member.review_request_id]
        for member in sorted(members, key=lambda item: (item.position, item.pk))
    ]

    # Category publication and future Product category transfer share the
    # Category identity serialization boundary. Lock every affected child and
    # parent Category in stable PK order after member revision locks, but
    # before dependency validation can acquire Product-family identity locks.
    # The earlier group-creation lock is not sufficient: publication may occur
    # much later, after hierarchy state has changed.
    category_identity_ids = set()
    for request in requests:
        revision, _ = _request_revision(request)
        if isinstance(revision, CategoryRevision):
            category_identity_ids.add(revision.category_id)
            if revision.parent_revision_id:
                category_identity_ids.add(revision.parent_revision.category_id)
    if category_identity_ids:
        locked_category_ids = list(
            Category.objects.select_for_update()
            .filter(pk__in=category_identity_ids)
            .order_by("pk")
            .values_list("pk", flat=True)
        )
        if set(locked_category_ids) != category_identity_ids:
            raise ValidationError("هویت یکی از دسته‌بندی‌های وابسته برای انتشار معتبر نیست.")

    # Match lifecycle's identity -> role-assignment lock order. All revision
    # and dependent identity locks are acquired before permission checks lock
    # CatalogRoleAssignment rows.
    _validate_dependencies(requests)
    require_catalog_permissions(
        actor,
        [("catalog.publish", _request_revision(request)[0]) for request in requests],
    )

    revisions = _ordered_revisions(requests)
    # PostgreSQL relationship guards require this transaction-scoped publication context.
    from django.db import connection
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT set_config('pinmarket.catalog_publication_group_id', %s, true)",
            [str(group.pk)],
        )
    now = timezone.now()

    for revision in revisions:
        revision.full_clean()
        revision_field = _REVISION_TARGETS[type(revision)._meta.model_name][0]
        owner_field = (
            "relationship"
            if type(revision) is ProductRelationshipRevision
            else revision_field.removesuffix("_revision")
        )
        owner = getattr(revision, owner_field)
        revision.status = "PUBLISHED"
        revision.published_at = now
        revision.published_by = actor
        revision.save(update_fields=("status", "published_at", "published_by"))
        type(owner).objects.filter(pk=owner.pk).update(current_published_revision_id=revision.pk)
        request = next(
            request
            for request in requests
            if _revision_key(_request_revision(request)[0]) == _revision_key(revision)
        )
        CatalogReviewRequest.objects.filter(pk=request.pk).update(
            status=CatalogReviewRequest.Status.PUBLISHED,
            published_at=now,
        )
        record_catalog_event(
            actor=actor,
            action="REVISION_PUBLISHED",
            entity=owner,
            revision=revision,
            event_type="catalog.revision.published.v1",
            payload={
                "publication_group_id": group.pk,
                "publication_group_public_id": str(group.public_id),
                "review_request_id": request.pk,
            },
        )

    CatalogPublicationGroup.objects.filter(pk=group.pk).update(
        status=CatalogPublicationGroup.Status.PUBLISHED,
        published_at=now,
    )
    record_catalog_event(
        actor=actor,
        action="PUBLICATION_GROUP_PUBLISHED",
        entity=group,
        event_type="catalog.publication_group.published.v1",
        payload={
            "group_id": group.pk,
            "group_public_id": str(group.public_id),
            "member_count": len(members),
            "revision_ids": [revision.pk for revision in revisions],
        },
    )
    group.status = CatalogPublicationGroup.Status.PUBLISHED
    group.published_at = now
    return group
