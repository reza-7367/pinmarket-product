import uuid

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from catalog.models import (
    CatalogAuditEvent, CatalogOutboxEvent, CatalogRoleAssignment,
    CatalogReviewRequest, CatalogPublicationGroupMember, CatalogMediaUsage,
    ProductCategoryTransfer, ProductCategoryTransferDecision, ProductCategoryAssignment,
)
from .event_registry import validate_event_contract


_REVISION_OWNER_FIELDS = {
    "categoryrevision": ("category", "Category"),
    "productrevision": ("product", "Product"),
    "productmodelrevision": ("product_model", "ProductModel"),
    "productvariantrevision": ("product_variant", "ProductVariant"),
    "attributedefinitionrevision": ("attribute_definition", "AttributeDefinition"),
    "attributechoicerevision": ("attribute_choice", "AttributeChoice"),
    "brandrevision": ("brand", "Brand"),
    "variantpackagerevision": ("variant_package", "VariantPackage"),
    "productrelationshiprevision": ("relationship", "ProductRelationship"),
}



def _validate_event_semantics(*, actor, action, entity, revision, payload):
    """Bind governance event claims to the persisted rows they describe."""
    entity_type = entity._meta.label_lower
    if entity_type == "catalog.catalogscope":
        if "scope_id" in payload and payload["scope_id"] != entity.pk:
            raise ValidationError("رویداد دامنه به شناسه Scope دیگری اشاره می‌کند.")
        if "scope_id" not in payload and action != "CATALOG_ADMIN_BOOTSTRAPPED":
            raise ValidationError("شناسه Scope برای این رویداد الزامی است.")
        if "scope_type" in payload and payload["scope_type"] != entity.scope_type:
            raise ValidationError("نوع دامنه در رویداد با رکورد Scope سازگار نیست.")



    if action == "CATALOG_ADMIN_BOOTSTRAPPED":
        bootstrap_assignment = CatalogRoleAssignment.objects.filter(
            pk=payload["assignment_id"]
        ).values("user_id", "role", "scope_id", "is_active", "created_by_id").first()
        if (
            entity_type != "catalog.catalogscope"
            or entity.scope_type != "GLOBAL"
            or bootstrap_assignment is None
            or bootstrap_assignment["user_id"] != payload["user_id"]
            or bootstrap_assignment["role"] != "CATALOG_ADMIN"
            or bootstrap_assignment["scope_id"] != entity.pk
            or not bootstrap_assignment["is_active"]
            or bootstrap_assignment["created_by_id"] != actor.pk
            or payload["user_id"] != actor.pk
        ):
            raise ValidationError("رویداد راه‌اندازی مدیر سراسری با انتساب واقعی و Actor سازگار نیست.")

    # Category-transfer events are bound to the immutable transfer aggregate,
    # its actual decisions, and the append-only assignment-history row.
    if entity_type == "catalog.productcategorytransfer":
        transfer = ProductCategoryTransfer.objects.filter(pk=entity.pk).values(
            "product_id", "source_category_id", "target_category_id", "submitted_by_id"
        ).first()
        if transfer is None or any(
            payload.get(field) != transfer[column]
            for field, column in (
                ("product_id", "product_id"),
                ("source_category_id", "source_category_id"),
                ("target_category_id", "target_category_id"),
            )
        ):
            raise ValidationError("ادعاهای هویت انتقال دسته با رکورد واقعی سازگار نیست.")
        if "transfer_request_id" in payload and payload["transfer_request_id"] != entity.pk:
            raise ValidationError("شناسه درخواست انتقال در رویداد معتبر نیست.")
        if action == "PRODUCT_CATEGORY_TRANSFER_SUBMITTED" and payload["required_approvals"] != 2:
            raise ValidationError("انتقال دسته باید دقیقاً دو تأیید مستقل داشته باشد.")

        if action in {
            "PRODUCT_CATEGORY_TRANSFER_SOURCE_APPROVED",
            "PRODUCT_CATEGORY_TRANSFER_TARGET_APPROVED",
            "PRODUCT_CATEGORY_TRANSFER_REJECTED",
        }:
            decision = ProductCategoryTransferDecision.objects.filter(
                pk=payload["decision_id"], transfer_id=entity.pk
            ).values(
                "side", "decision", "reviewer_id", "authority_assignment_id", "authority_scope_id"
            ).first()
            expected_decision = "REJECT" if action == "PRODUCT_CATEGORY_TRANSFER_REJECTED" else "APPROVE"
            if decision is None or any((
                decision["side"] != payload["decision_side"],
                decision["decision"] != expected_decision,
                decision["reviewer_id"] != payload["reviewer_user_id"],
                decision["authority_assignment_id"] != payload["authority_assignment_id"],
                decision["authority_scope_id"] != payload["authority_scope_id"],
            )):
                raise ValidationError("تصمیم انتقال با ادعاهای رویداد سازگار نیست.")

        if action == "PRODUCT_CATEGORY_TRANSFER_COMMITTED":
            source_decision = ProductCategoryTransferDecision.objects.filter(
                pk=payload["source_decision_id"], transfer_id=entity.pk,
                side="SOURCE", decision="APPROVE",
            ).values("reviewer_id", "authority_assignment_id").first()
            target_decision = ProductCategoryTransferDecision.objects.filter(
                pk=payload["target_decision_id"], transfer_id=entity.pk,
                side="TARGET", decision="APPROVE",
            ).values("reviewer_id", "authority_assignment_id").first()
            assignment = ProductCategoryAssignment.objects.filter(
                pk=payload["assignment_history_id"], transfer_id=entity.pk,
                product_id=transfer["product_id"],
                previous_category_id=transfer["source_category_id"],
                category_id=transfer["target_category_id"],
                assignment_type="TRANSFER",
            ).exists()
            if (
                source_decision is None or target_decision is None or not assignment
                or transfer["submitted_by_id"] != payload["submitter_user_id"]
                or source_decision["reviewer_id"] != payload["source_reviewer_user_id"]
                or target_decision["reviewer_id"] != payload["target_reviewer_user_id"]
                or source_decision["authority_assignment_id"] != payload["source_authority_assignment_id"]
                or target_decision["authority_assignment_id"] != payload["target_authority_assignment_id"]
            ):
                raise ValidationError("رویداد اعمال انتقال با تصمیم‌ها یا تاریخچه انتساب سازگار نیست.")

    # Identity lifecycle events pin both the aggregate identity and its request.
    if "identity_id" in payload:
        if payload["identity_id"] != entity.pk or payload["identity_type"] != entity_type:
            raise ValidationError("هویت چرخه عمر در رویداد با Aggregate واقعی سازگار نیست.")
        lifecycle_request_id = payload.get("request_id", payload.get("review_request_id"))
        if (
            lifecycle_request_id is None
            or payload.get("review_request_id", lifecycle_request_id) != lifecycle_request_id
        ):
            raise ValidationError("شناسه درخواست چرخه عمر در رویداد وجود ندارد یا ناسازگار است.")
        lifecycle_request = CatalogReviewRequest.objects.filter(pk=lifecycle_request_id).first()
        if lifecycle_request is None or not any(
            field.is_relation
            and field.many_to_one
            and field.remote_field.model is type(entity)
            and getattr(lifecycle_request, f"{field.name}_id") == entity.pk
            for field in CatalogReviewRequest._meta.fields
        ):
            raise ValidationError("درخواست چرخه عمر به هویت ثبت‌شده در رویداد تعلق ندارد.")

    # Review events must point to the exact persisted request and target.
    request_id = payload.get("review_request_id")
    if request_id is not None:
        if payload.get("request_id", request_id) != request_id:
            raise ValidationError("شناسه درخواست بازبینی در فیلدهای رویداد یکسان نیست.")
        request = CatalogReviewRequest.objects.filter(pk=request_id).first()
        if request is None:
            raise ValidationError("درخواست بازبینی ادعاشده در رویداد وجود ندارد.")
        target = revision if revision is not None else entity
        target_matches = any(
            field.is_relation
            and field.many_to_one
            and field.remote_field.model is type(target)
            and getattr(request, f"{field.name}_id") == target.pk
            for field in CatalogReviewRequest._meta.fields
        )
        if not target_matches:
            raise ValidationError("هدف درخواست بازبینی با هویت/نسخه رویداد سازگار نیست.")

    # Publication group events are bound to their immutable identity and members.
    if entity_type == "catalog.catalogpublicationgroup":
        if payload.get("group_id") != entity.pk or str(payload.get("group_public_id")) != str(entity.public_id):
            raise ValidationError("شناسه گروه انتشار در رویداد با گروه واقعی سازگار نیست.")
        members = list(
            CatalogPublicationGroupMember.objects.filter(group_id=entity.pk)
            .select_related("review_request").order_by("position", "pk")
        )
        if action == "PUBLICATION_GROUP_CREATED":
            member_request_ids = [member.review_request_id for member in members]
            if payload["review_request_ids"] != member_request_ids:
                raise ValidationError("فهرست درخواست‌های رویداد با اعضای گروه انتشار سازگار نیست.")
        elif action == "PUBLICATION_GROUP_PUBLISHED":
            revision_ids = []
            for member in members:
                request = member.review_request
                for field in CatalogReviewRequest._meta.fields:
                    if (
                        field.is_relation and field.many_to_one
                        and field.remote_field.model._meta.model_name in _REVISION_OWNER_FIELDS
                    ):
                        value = getattr(request, f"{field.name}_id")
                        if value is not None:
                            revision_ids.append(value)
            # Revision primary keys are only unique within their own tables.
            # Different revision types in one group may legitimately share the
            # same integer PK, so compare the exact multiset rather than
            # incorrectly requiring globally unique integer IDs.
            if (payload["member_count"] != len(members)
                    or sorted(payload["revision_ids"]) != sorted(revision_ids)):
                raise ValidationError("شمار اعضا یا نسخه‌های گروه انتشار با رکوردهای واقعی سازگار نیست.")

    if action == "REVISION_PUBLISHED":
        member_exists = CatalogPublicationGroupMember.objects.filter(
            group_id=payload["publication_group_id"],
            group__public_id=payload["publication_group_public_id"],
            review_request_id=payload["review_request_id"],
        ).exists()
        if not member_exists:
            raise ValidationError("رویداد انتشار به عضویت واقعی نسخه در گروه انتشار اشاره نمی‌کند.")

    if action in {"CATALOG_MEDIA_USAGE_ADDED", "CATALOG_MEDIA_USAGE_REMOVED"}:
        owner_fields = {
            "productrevision": "product_revision",
            "productmodelrevision": "product_model_revision",
            "productvariantrevision": "product_variant_revision",
            "variantpackagerevision": "variant_package_revision",
        }
        owner_field = owner_fields.get(getattr(revision, "_meta", None).model_name if revision else "")
        usage_record = None if owner_field is None else CatalogMediaUsage.objects.filter(
            pk=payload["usage_id"],
            **{f"{owner_field}_id": revision.pk},
            media_asset_id=payload["asset_id"],
            media_derivative_id=payload["derivative_id"],
        ).values("usage_role", "position", "is_primary").first()
        if usage_record is None:
            raise ValidationError("رویداد رسانه با مصرف رسانه متصل به نسخه دقیق سازگار نیست.")
        if action == "CATALOG_MEDIA_USAGE_ADDED" and any(
            usage_record[field] != payload[field]
            for field in ("usage_role", "position", "is_primary")
        ):
            raise ValidationError("مشخصات مصرف رسانه در رویداد با رکورد واقعی سازگار نیست.")

    if action not in {"CATALOG_ROLE_GRANTED", "CATALOG_ROLE_REVOKED"}:
        return
    if entity_type != "catalog.catalogscope":
        raise ValidationError("رویداد تغییر نقش باید به هویت Scope متصل باشد.")

    assignment = CatalogRoleAssignment.objects.filter(
        pk=payload["assignment_id"]
    ).values(
        "user_id", "role", "scope_id", "is_active",
        "created_by_id", "revoked_by_id",
    ).first()
    if assignment is None or (
        assignment["user_id"] != payload["user_id"]
        or assignment["role"] != payload["role"]
        or assignment["scope_id"] != entity.pk
    ):
        raise ValidationError("انتساب نقش با ادعاهای رویداد سازگار نیست.")

    authority = CatalogRoleAssignment.objects.filter(
        pk=payload["authority_assignment_id"]
    ).values("user_id", "role", "scope_id", "is_active", "revoked_by_id").first()
    actor_field = "grantor_user_id" if action == "CATALOG_ROLE_GRANTED" else "revoker_user_id"
    role_field = "grantor_role" if action == "CATALOG_ROLE_GRANTED" else "revoker_role"
    authority_matches_actor = (
        authority is not None
        and authority["user_id"] == actor.pk == payload[actor_field]
        and authority["role"] == payload[role_field]
        and authority["scope_id"] == payload["authority_scope_id"]
    )
    self_revocation_authority = (
        action == "CATALOG_ROLE_REVOKED"
        and payload["authority_assignment_id"] == payload["assignment_id"]
        and authority_matches_actor
        and not authority["is_active"]
        and authority["revoked_by_id"] == actor.pk
    )
    authority_valid = authority_matches_actor and (
        authority["is_active"] or self_revocation_authority
    )
    if not authority_valid:
        raise ValidationError("منشأ اختیار ثبت‌شده در رویداد با انتساب فعال Actor سازگار نیست.")

    if action == "CATALOG_ROLE_GRANTED":
        if not assignment["is_active"] or assignment["created_by_id"] != actor.pk:
            raise ValidationError("رویداد اعطای نقش با انتساب ایجادشده سازگار نیست.")
    elif assignment["is_active"] or assignment["revoked_by_id"] != actor.pk:
        raise ValidationError("رویداد لغو نقش با وضعیت لغوشده انتساب سازگار نیست.")

def _authenticated_actor(actor):
    return actor if actor is not None and getattr(actor, "is_authenticated", False) else None


def _validate_revision_owner(entity, revision):
    if revision is None:
        return "", None
    model_name = revision._meta.model_name
    mapping = _REVISION_OWNER_FIELDS.get(model_name)
    if mapping is None:
        raise ValidationError("نوع نسخه برای ممیزی کاتالوگ پشتیبانی نمی‌شود.")
    owner_field, expected_model = mapping
    if (
        revision._meta.get_field(owner_field).remote_field.model.__name__ != expected_model
        or entity._meta.model_name != expected_model.lower()
    ):
        raise ValidationError("نوع هویت و نسخه برای ممیزی سازگار نیست.")
    if getattr(revision, f"{owner_field}_id") != entity.pk:
        raise ValidationError("نسخه ممیزی‌شونده متعلق به هویت مشخص‌شده نیست.")
    return revision._meta.label_lower, revision.pk


@transaction.atomic
def record_catalog_event(
    *,
    actor,
    action,
    entity,
    event_type,
    payload=None,
    revision=None,
    before_state=None,
    after_state=None,
    reason="",
    correlation_id=None,
    event_id=None,
):
    """
    Atomically append one immutable audit row and its idempotent outbox event.
    Call only from an already-authorized catalog domain service, inside its transaction.
    """
    if entity is None or getattr(entity, "pk", None) is None:
        raise ValidationError("هویت ثبت‌شده برای رویداد کاتالوگ الزامی است.")
    if not isinstance(action, str) or not action.strip() or len(action) > 64:
        raise ValidationError({"action": "کد عملیات ممیزی معتبر نیست."})
    if not isinstance(event_type, str) or not event_type.strip() or len(event_type) > 96:
        raise ValidationError({"event_type": "نوع رویداد Outbox معتبر نیست."})

    event_id = event_id or uuid.uuid4()
    correlation_id = correlation_id or uuid.uuid4()
    entity_type = entity._meta.label_lower
    revision_type, revision_id = _validate_revision_owner(entity, revision)
    actor = _authenticated_actor(actor)
    if actor is None or not getattr(actor, "is_active", False) or not getattr(actor, "pk", None):
        raise ValidationError("رویدادهای کاتالوگ باید Actor فعال و احراز هویت‌شده داشته باشند.")
    try:
        validate_event_contract(
            action=action.strip(),
            event_type=event_type.strip(),
            entity_type=entity_type,
            revision_type=revision_type,
            payload=payload if payload is not None else {},
        )
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    _validate_event_semantics(
        actor=actor,
        action=action.strip(),
        entity=entity,
        revision=revision,
        payload=payload if payload is not None else {},
    )

    audit_defaults = {
        "actor": actor,
        "action": action.strip(),
        "entity_type": entity_type,
        "entity_id": entity.pk,
        "revision_type": revision_type,
        "revision_id": revision_id,
        "before_state": before_state,
        "after_state": after_state,
        "reason": reason or "",
        "correlation_id": correlation_id,
    }
    audit, audit_created = CatalogAuditEvent.objects.get_or_create(
        event_id=event_id, defaults=audit_defaults
    )
    if not audit_created:
        for field, value in audit_defaults.items():
            current = getattr(audit, f"{field}_id" if field == "actor" else field)
            expected = getattr(value, "pk", None) if field == "actor" else value
            if current != expected:
                raise ValidationError("شناسه رویداد ممیزی قبلاً با محتوای متفاوت استفاده شده است.")

    outbox_payload = {
        "event_id": str(event_id),
        "event_type": event_type,
        "schema_version": 1,
        "audit_event_id": audit.pk,
        "action": action.strip(),
        "entity_type": entity_type,
        "entity_id": entity.pk,
        "revision_type": revision_type,
        "revision_id": revision_id,
        "correlation_id": str(correlation_id),
        "data": payload or {},
    }
    outbox_defaults = {
        "event_type": event_type,
        "aggregate_type": entity_type,
        "aggregate_id": entity.pk,
        "schema_version": 1,
        "payload": outbox_payload,
        "status": CatalogOutboxEvent.Status.PENDING,
        "attempt_count": 0,
        "next_attempt_at": timezone.now(),
    }
    outbox, outbox_created = CatalogOutboxEvent.objects.get_or_create(
        event_id=event_id, defaults=outbox_defaults
    )
    if not outbox_created:
        immutable_expected = {
            "event_type": event_type,
            "aggregate_type": entity_type,
            "aggregate_id": entity.pk,
            "schema_version": 1,
            "payload": outbox_payload,
        }
        if any(getattr(outbox, field) != value for field, value in immutable_expected.items()):
            raise ValidationError("شناسه رویداد Outbox قبلاً با محتوای متفاوت استفاده شده است.")
    return audit, outbox, audit_created, outbox_created
