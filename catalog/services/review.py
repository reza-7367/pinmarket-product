from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from catalog.models import (
    AttributeChoiceRevision,
    AttributeDefinitionRevision,
    BrandRevision,
    CatalogReviewDecision,
    CatalogReviewRequest,
    CategoryRevision,
    ProductModelRevision,
    ProductRevision,
    ProductVariantRevision,
    ProductRelationshipRevision,
    VariantPackageRevision,
    Product, ProductModel, ProductVariant,
)
from catalog.services.authorization import has_catalog_permission, require_catalog_permissions
from catalog.services.audit import record_catalog_event


_REVISION_TARGETS = {
    "categoryrevision": "category_revision",
    "productrevision": "product_revision",
    "productmodelrevision": "product_model_revision",
    "productvariantrevision": "product_variant_revision",
    "attributedefinitionrevision": "attribute_definition_revision",
    "attributechoicerevision": "attribute_choice_revision",
    "brandrevision": "brand_revision",
    "variantpackagerevision": "variant_package_revision",
    "productrelationshiprevision": "product_relationship_revision",
}
_REVISION_OWNER_FIELDS = {
    **{field: field.removesuffix("_revision") for field in _REVISION_TARGETS.values()},
    "product_relationship_revision": "relationship",
}
_IDENTITY_TARGETS = {
    Product: "product_identity",
    ProductModel: "product_model_identity",
    ProductVariant: "product_variant_identity",
}
_IDENTITY_ACTIONS = {
    CatalogReviewRequest.Action.RETIRE: "catalog.retire",
    CatalogReviewRequest.Action.RECOVER: "catalog.recover",
}
_IDENTITY_EVENT_NAMES = {
    Product: "product",
    ProductModel: "product_model",
    ProductVariant: "product_variant",
}
_REVISION_CLASSES = (
    CategoryRevision,
    ProductRevision,
    ProductModelRevision,
    ProductVariantRevision,
    AttributeDefinitionRevision,
    AttributeChoiceRevision,
    BrandRevision,
    VariantPackageRevision,
    ProductRelationshipRevision,
)
_SENSITIVE_ACTIONS = {
    CatalogReviewRequest.Action.MERGE,
}


def _actor(actor):
    if actor is None or not getattr(actor, "is_authenticated", False) or not getattr(actor, "is_active", False) or not actor.pk:
        raise PermissionDenied("کاربر فعال و احراز هویت‌شده لازم است.")
    return actor


def _revision_owner(revision):
    if not isinstance(revision, _REVISION_CLASSES) or not revision.pk:
        raise ValidationError("نسخه کاتالوگ معتبر و ذخیره‌شده لازم است.")
    model_name = revision._meta.model_name
    field = _REVISION_TARGETS.get(model_name)
    if not field:
        raise ValidationError("نوع نسخه برای گردش‌کار بازبینی پشتیبانی نمی‌شود.")
    owner_field = _REVISION_OWNER_FIELDS[field]
    return field, getattr(revision, owner_field)


def _request_target(request):
    for field in _REVISION_TARGETS.values():
        revision = getattr(request, field, None)
        if revision is not None:
            owner_field = _REVISION_OWNER_FIELDS[field]
            return revision, getattr(revision, owner_field), revision
    for field in _IDENTITY_TARGETS.values():
        identity = getattr(request, field, None)
        if identity is not None:
            return identity, identity, None
    raise ValidationError("درخواست بازبینی فاقد هدف معتبر است.")


def _audit(*, actor, request, entity, revision=None, action, event_type, payload, before_state=None, after_state=None):
    return record_catalog_event(
        actor=actor,
        action=action,
        entity=entity,
        revision=revision,
        event_type=event_type,
        payload={"review_request_id": request.pk, **payload},
        before_state=before_state,
        after_state=after_state,
        reason=request.reason,
    )


@transaction.atomic
def submit_catalog_revision(*, revision, actor, reason, action=CatalogReviewRequest.Action.PUBLISH, required_approvals=None):
    actor = _actor(actor)
    if not isinstance(revision, _REVISION_CLASSES):
        raise ValidationError("نوع نسخه برای ارسال به بازبینی پشتیبانی نمی‌شود.")
    revision_model = type(revision)
    revision = revision_model.objects.select_for_update().get(pk=revision.pk)
    if revision.status != "DRAFT":
        raise ValidationError("فقط نسخه پیش‌نویس قابل ارسال برای بازبینی است.")
    field, entity = _revision_owner(revision)
    if action in (CatalogReviewRequest.Action.RETIRE, CatalogReviewRequest.Action.RECOVER):
        raise ValidationError("RETIRE و RECOVER فقط برای هدف هویتی مجاز هستند.")
    if action not in CatalogReviewRequest.Action.values:
        raise ValidationError({"action": "نوع عملیات بازبینی معتبر نیست."})
    permission_code = (
        "catalog.merge_request"
        if action == CatalogReviewRequest.Action.MERGE
        else "catalog.submit_review"
    )
    if not has_catalog_permission(actor, permission_code, obj=revision, lock=True):
        raise PermissionDenied("مجوز ثبت این نوع درخواست بازبینی را ندارید.")
    required = 2 if action in _SENSITIVE_ACTIONS else (1 if required_approvals is None else required_approvals)
    if required not in (1, 2):
        raise ValidationError({"required_approvals": "تعداد تأییدها باید یک یا دو باشد."})
    if action in _SENSITIVE_ACTIONS and required != 2:
        raise ValidationError("عملیات حساس به دو تأییدکننده مستقل نیاز دارد.")
    if action != CatalogReviewRequest.Action.PUBLISH and action not in _SENSITIVE_ACTIONS:
        raise ValidationError("نوع عملیات بازبینی پشتیبانی نمی‌شود.")
    if not (reason or "").strip():
        raise ValidationError({"reason": "دلیل ارسال برای بازبینی الزامی است."})
    request = CatalogReviewRequest(
        **{field: revision},
        action=action,
        status=CatalogReviewRequest.Status.SUBMITTED,
        submitter=actor,
        reason=reason.strip(),
        required_approvals=required,
        submitted_at=timezone.now(),
    )
    request.save()
    _audit(
        actor=actor, request=request, revision=revision, entity=entity,
        action="REVISION_SUBMITTED", event_type="catalog.revision.submitted.v1",
        payload={"action": action, "required_approvals": required},
    )
    return request


@transaction.atomic
def start_catalog_review(*, request_id, actor):
    actor = _actor(actor)
    request = CatalogReviewRequest.objects.select_for_update().get(pk=request_id)
    target, entity, revision = _request_target(request)
    if not has_catalog_permission(actor, "catalog.review", obj=target, lock=True):
        raise PermissionDenied("مجوز بازبینی این هدف را ندارید.")
    if request.status != CatalogReviewRequest.Status.SUBMITTED:
        raise ValidationError("فقط درخواست ارسال‌شده قابل ورود به صف بررسی است.")
    CatalogReviewRequest.objects.filter(pk=request.pk).update(
        status=CatalogReviewRequest.Status.IN_REVIEW
    )
    request.status = CatalogReviewRequest.Status.IN_REVIEW
    _audit(
        actor=actor, request=request, revision=revision, entity=entity,
        action="REVIEW_STARTED", event_type="catalog.review.started.v1", payload={},
    )
    return request


@transaction.atomic
def decide_catalog_review(*, request_id, reviewer, decision, comment=""):
    reviewer = _actor(reviewer)
    # Identity lifecycle operations use a global lock order:
    # identity chain -> review request -> role assignment. Submission already
    # follows identity -> role assignment; taking the request/assignment first
    # here could deadlock with a concurrent lifecycle submission.
    request = CatalogReviewRequest.objects.get(pk=request_id)
    target, entity, revision = _request_target(request)
    locked_identity = None
    if revision is None:
        from catalog.services.lifecycle import lock_identity_chain

        locked_identity = lock_identity_chain(entity)
        request = CatalogReviewRequest.objects.select_for_update().get(pk=request_id)
        target, entity, revision = _request_target(request)
        # The database makes the request target immutable; use the freshly
        # locked identity row for all subsequent checks and state changes.
        entity = locked_identity
        target = locked_identity
    else:
        request = CatalogReviewRequest.objects.select_for_update().get(pk=request_id)
        target, entity, revision = _request_target(request)

    if request.status != CatalogReviewRequest.Status.IN_REVIEW:
        raise ValidationError("فقط درخواست در حال بررسی تصمیم‌پذیر است.")
    creator_id = revision.created_by_id if revision is not None else entity.created_by_id
    if reviewer.pk == request.submitter_id or reviewer.pk == creator_id:
        raise PermissionDenied("ثبت‌کننده یا ایجادکننده نسخه نمی‌تواند بازبین یا تأییدکننده همان تغییر باشد.")
    require_catalog_permissions(
        reviewer,
        [
            ("catalog.review", target),
            ("catalog.approve", target),
        ],
    )
    if decision not in CatalogReviewDecision.Decision.values:
        raise ValidationError({"decision": "تصمیم باید APPROVE یا REJECT باشد."})
    row = CatalogReviewDecision.objects.create(
        request=request, reviewer=reviewer, decision=decision, comment=(comment or "").strip()
    )
    if decision == CatalogReviewDecision.Decision.REJECT:
        new_status = CatalogReviewRequest.Status.REJECTED
        decided_at = timezone.now()
    else:
        approvals = request.decisions.filter(decision=CatalogReviewDecision.Decision.APPROVE).count()
        new_status = (
            CatalogReviewRequest.Status.APPROVED
            if approvals >= request.required_approvals
            else CatalogReviewRequest.Status.IN_REVIEW
        )
        decided_at = timezone.now() if new_status == CatalogReviewRequest.Status.APPROVED else None
    if new_status != request.status:
        CatalogReviewRequest.objects.filter(pk=request.pk).update(
            status=new_status, decided_at=decided_at
        )
        request.status = new_status
        request.decided_at = decided_at

    if new_status == CatalogReviewRequest.Status.APPROVED and revision is None:
        from django.db import connection

        identity = locked_identity
        before_status = identity.lifecycle_status
        after_status = (
            "RETIRED"
            if request.action == CatalogReviewRequest.Action.RETIRE
            else "ACTIVE"
        )
        expected_status = "ACTIVE" if after_status == "RETIRED" else "RETIRED"
        if before_status != expected_status:
            raise ValidationError("وضعیت هویت پیش از اجرای درخواست تغییر کرده است.")
        if request.action not in _IDENTITY_ACTIONS:
            raise ValidationError("عملیات درخواست با هدف هویتی سازگار نیست.")

        now = timezone.now()
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT set_config('pinmarket.catalog_lifecycle_request_id', %s, true)",
                [str(request.pk)],
            )
        type(identity).objects.filter(pk=identity.pk).update(
            lifecycle_status=after_status,
            lifecycle_changed_at=now,
            lifecycle_changed_by=reviewer,
        )
        CatalogReviewRequest.objects.filter(pk=request.pk).update(
            status=CatalogReviewRequest.Status.APPLIED
        )
        request.status = CatalogReviewRequest.Status.APPLIED
        event_suffix = "retired" if after_status == "RETIRED" else "recovered"
        model_name = _IDENTITY_EVENT_NAMES[type(identity)]
        action_name = f"{model_name.upper()}_{'RETIRED' if after_status == 'RETIRED' else 'RECOVERED'}"
        _audit(
            actor=reviewer,
            request=request,
            entity=identity,
            action=action_name,
            event_type=f"catalog.{model_name}.{event_suffix}.v1",
            payload={
                "identity_type": identity._meta.label_lower,
                "identity_id": identity.pk,
                "before_status": before_status,
                "after_status": after_status,
                "request_id": request.pk,
                "approved_by": list(
                    request.decisions.filter(decision=CatalogReviewDecision.Decision.APPROVE)
                    .order_by("created_at", "pk")
                    .values_list("reviewer_id", flat=True)
                ),
            },
            before_state={
                "lifecycle_status": before_status,
                "lifecycle_changed_at": identity.lifecycle_changed_at.isoformat() if identity.lifecycle_changed_at else None,
                "lifecycle_changed_by_id": identity.lifecycle_changed_by_id,
            },
            after_state={
                "lifecycle_status": after_status,
                "lifecycle_changed_at": now.isoformat(),
                "lifecycle_changed_by_id": reviewer.pk,
            },
        )

    _audit(
        actor=reviewer, request=request, revision=revision, entity=entity,
        action=f"REVIEW_{decision}", event_type=f"catalog.review.{decision.lower()}.v1",
        payload={"decision_id": row.pk, "status": request.status, "comment": row.comment},
    )
    return row


@transaction.atomic
def withdraw_catalog_review(*, request_id, actor):
    actor = _actor(actor)
    request = CatalogReviewRequest.objects.select_for_update().get(pk=request_id)
    target, entity, revision = _request_target(request)
    if request.submitter_id != actor.pk:
        raise PermissionDenied("فقط ثبت‌کننده درخواست می‌تواند آن را پس بگیرد.")
    if request.status not in (CatalogReviewRequest.Status.SUBMITTED, CatalogReviewRequest.Status.IN_REVIEW):
        raise ValidationError("این درخواست در وضعیت فعلی قابل پس‌گرفتن نیست.")
    if not has_catalog_permission(actor, "catalog.submit_review", obj=target, lock=True):
        raise PermissionDenied("مجوز مدیریت درخواست بازبینی را ندارید.")
    decided_at = timezone.now()
    CatalogReviewRequest.objects.filter(pk=request.pk).update(
        status=CatalogReviewRequest.Status.WITHDRAWN, decided_at=decided_at
    )
    request.status = CatalogReviewRequest.Status.WITHDRAWN
    request.decided_at = decided_at
    _audit(
        actor=actor, request=request, revision=revision, entity=entity,
        action="REVIEW_WITHDRAWN", event_type="catalog.review.withdrawn.v1", payload={},
    )
    return request


@transaction.atomic
def submit_catalog_identity_lifecycle(*, identity, actor, reason, action):
    """Submit a two-person RETIRE/RECOVER request for a Product identity."""
    actor = _actor(actor)
    identity_field = _IDENTITY_TARGETS.get(type(identity))
    if identity_field is None or not getattr(identity, "pk", None):
        raise ValidationError(
            "هدف باید هویت ذخیره‌شده Product، ProductModel یا ProductVariant باشد."
        )
    if action not in _IDENTITY_ACTIONS:
        raise ValidationError({"action": "عملیات هویتی باید RETIRE یا RECOVER باشد."})
    if not (reason or "").strip():
        raise ValidationError({"reason": "دلیل ارسال برای بازبینی الزامی است."})

    from catalog.services.lifecycle import lock_identity_chain

    identity = lock_identity_chain(identity)
    expected_status = "ACTIVE" if action == CatalogReviewRequest.Action.RETIRE else "RETIRED"
    if identity.lifecycle_status != expected_status:
        raise ValidationError("وضعیت فعلی هویت با عملیات درخواستی سازگار نیست.")
    if not has_catalog_permission(actor, "catalog.submit_review", obj=identity, lock=True):
        raise PermissionDenied("مجوز ارسال درخواست چرخه عمر این هویت را ندارید.")
    if not has_catalog_permission(actor, _IDENTITY_ACTIONS[action], obj=identity, lock=True):
        raise PermissionDenied("مجوز اختصاصی این عملیات چرخه عمر را ندارید.")

    active_statuses = (
        CatalogReviewRequest.Status.SUBMITTED,
        CatalogReviewRequest.Status.IN_REVIEW,
        CatalogReviewRequest.Status.APPROVED,
    )
    if CatalogReviewRequest.objects.filter(
        **{identity_field: identity}, status__in=active_statuses
    ).exists():
        raise ValidationError("برای این هویت یک درخواست چرخه عمر فعال وجود دارد.")

    request = CatalogReviewRequest(
        **{identity_field: identity},
        action=action,
        status=CatalogReviewRequest.Status.SUBMITTED,
        submitter=actor,
        reason=reason.strip(),
        required_approvals=2,
        submitted_at=timezone.now(),
    )
    request.save()
    _audit(
        actor=actor,
        request=request,
        entity=identity,
        action=f"{_IDENTITY_EVENT_NAMES[type(identity)].upper()}_{action}_SUBMITTED",
        event_type=f"catalog.{_IDENTITY_EVENT_NAMES[type(identity)]}.{action.lower()}.submitted.v1",
        payload={
            "identity_type": identity._meta.label_lower,
            "identity_id": identity.pk,
            "required_approvals": 2,
        },
    )
    return request
