import re

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from catalog.models import (
    GTINAssignment, GTINChangeEvent, GTINChangeRequest, GTINCurrentAssignment,
    GTINIdentifier, ProductVariant, VariantPackageRevision,
)
from catalog.services.authorization import require_catalog_permission, require_catalog_permissions
from catalog.services.lifecycle import lock_identity_set


_DIGIT_TRANSLATION = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def normalize_gtin(value):
    if not isinstance(value, str):
        raise ValidationError({"gtin": "GTIN باید به‌صورت رشته ارسال شود."})
    compact = value.translate(_DIGIT_TRANSLATION).strip().replace("-", "").replace(" ", "")
    if not re.fullmatch(r"(?:[0-9]{8}|[0-9]{12}|[0-9]{13}|[0-9]{14})", compact):
        raise ValidationError({"gtin": "GTIN باید ۸، ۱۲، ۱۳ یا ۱۴ رقم داشته باشد."})
    total = sum(int(char) * (3 if offset % 2 == 0 else 1) for offset, char in enumerate(reversed(compact[:-1])))
    if (10 - total % 10) % 10 != int(compact[-1]):
        raise ValidationError({"gtin": "رقم کنترلی GTIN معتبر نیست."})
    return compact.zfill(14)


def _actor(actor):
    if (
        actor is None
        or not getattr(actor, "is_authenticated", False)
        or not getattr(actor, "is_active", False)
        or not getattr(actor, "pk", None)
    ):
        raise ValidationError("کاربر فعال و احراز هویت‌شده برای این عملیات الزامی است.")
    return actor


def _event(request, event_type, actor, note=""):
    GTINChangeEvent.objects.create(request=request, event_type=event_type, actor=actor, note=note or "")


def _identifier(gtin, actor):
    item, _ = GTINIdentifier.objects.get_or_create(gtin14=normalize_gtin(gtin), defaults={"created_by": actor})
    return item


def _lock_package_revision_context(revision_ids):
    """Lock package revisions, then their Product -> Model -> Variant identities."""
    ids = sorted(set(revision_ids))
    revisions = list(
        VariantPackageRevision.objects.select_for_update(of=("self",))
        .filter(pk__in=ids)
        .select_related("product_variant_revision")
        .order_by("pk")
    )
    if len(revisions) != len(ids):
        raise VariantPackageRevision.DoesNotExist(
            "A GTIN operation references a missing package revision."
        )
    variant_ids = sorted({
        revision.product_variant_revision.product_variant_id
        for revision in revisions
    })
    variants = list(ProductVariant.objects.filter(pk__in=variant_ids).order_by("pk"))
    if len(variants) != len(variant_ids):
        raise ProductVariant.DoesNotExist(
            "A GTIN package revision references a missing ProductVariant."
        )
    lock_identity_set(variants)
    return {revision.pk: revision for revision in revisions}


def _lock_current_assignment(*, assignment_id, expected_package_revision_id):
    current = GTINCurrentAssignment.objects.select_for_update(of=("self",)).select_related(
        "assignment", "package_revision__product_variant_revision"
    ).get(assignment_id=assignment_id)
    if current.package_revision_id != expected_package_revision_id:
        raise ValidationError("تخصیص جاری هم‌زمان تغییر کرده است؛ درخواست را دوباره ثبت کنید.")
    return current


def _permission_revisions(package_revisions):
    by_id = {
        revision.product_variant_revision_id: revision.product_variant_revision
        for revision in package_revisions
    }
    return [by_id[key] for key in sorted(by_id)]


def _ensure_no_pending(identifier=None, revision=None, prior=None):
    pending = GTINChangeRequest.objects.filter(status=GTINChangeRequest.Status.PENDING)
    if identifier and pending.filter(identifier=identifier).exists():
        raise ValidationError("برای این GTIN درخواست در انتظار بررسی وجود دارد.")
    if revision and pending.filter(target_revision=revision).exists():
        raise ValidationError("برای این نسخه بسته درخواست در انتظار بررسی وجود دارد.")
    if prior and pending.filter(prior_assignment=prior).exists():
        raise ValidationError("برای این تخصیص درخواست تغییر در انتظار بررسی وجود دارد.")


@transaction.atomic
def request_gtin_assignment(*, gtin, target_revision_id, requested_by, reason):
    actor = _actor(requested_by)
    revision = _lock_package_revision_context([target_revision_id])[target_revision_id]
    actor = require_catalog_permission(actor, "catalog.edit_draft", obj=revision.product_variant_revision)
    if revision.status != "PUBLISHED":
        raise ValidationError("GTIN فقط به نسخه منتشرشده بسته متصل می‌شود.")
    identifier = _identifier(gtin, actor)
    if GTINCurrentAssignment.objects.filter(package_revision=revision).exists():
        raise ValidationError("این نسخه بسته از قبل GTIN جاری دارد.")
    if GTINCurrentAssignment.objects.filter(identifier=identifier).exists():
        raise ValidationError("این GTIN فعال است؛ برای انتقال آن درخواست REASSIGN ثبت کنید.")
    _ensure_no_pending(identifier=identifier, revision=revision)
    request = GTINChangeRequest(action="ASSIGN", identifier=identifier, target_revision=revision, requested_by=actor, reason=(reason or "").strip())
    request.full_clean()
    request.save()
    _event(request, "REQUESTED", actor, request.reason)
    return request


@transaction.atomic
def request_gtin_revocation(*, assignment_id, requested_by, reason):
    actor = _actor(requested_by)
    snapshot = GTINCurrentAssignment.objects.select_related(
        "assignment", "package_revision__product_variant_revision"
    ).get(assignment_id=assignment_id)
    actor = require_catalog_permission(
        actor, "catalog.edit_draft",
        obj=snapshot.package_revision.product_variant_revision, lock=False,
    )
    source_revision = _lock_package_revision_context(
        [snapshot.package_revision_id]
    )[snapshot.package_revision_id]
    actor = require_catalog_permission(
        actor, "catalog.edit_draft", obj=source_revision.product_variant_revision
    )
    current = _lock_current_assignment(
        assignment_id=assignment_id,
        expected_package_revision_id=source_revision.pk,
    )
    _ensure_no_pending(prior=current.assignment)
    request = GTINChangeRequest(action="REVOKE", prior_assignment=current.assignment, requested_by=actor, reason=(reason or "").strip())
    request.full_clean()
    request.save()
    _event(request, "REQUESTED", actor, request.reason)
    return request


@transaction.atomic
def request_gtin_reassignment(*, assignment_id, target_revision_id, requested_by, reason):
    actor = _actor(requested_by)
    snapshot = GTINCurrentAssignment.objects.select_related(
        "assignment", "package_revision__product_variant_revision"
    ).get(assignment_id=assignment_id)
    target_snapshot = VariantPackageRevision.objects.select_related(
        "product_variant_revision"
    ).get(pk=target_revision_id)
    if target_revision_id == snapshot.package_revision_id:
        raise ValidationError("مقصد انتقال باید نسخه منتشرشده دیگری باشد.")
    preflight_revisions = _permission_revisions([
        snapshot.package_revision, target_snapshot,
    ])
    for review_revision in preflight_revisions:
        actor = require_catalog_permission(
            actor, "catalog.edit_draft", obj=review_revision, lock=False
        )
    locked_revisions = _lock_package_revision_context([
        snapshot.package_revision_id, target_revision_id,
    ])
    source_revision = locked_revisions[snapshot.package_revision_id]
    revision = locked_revisions[target_revision_id]
    require_catalog_permissions(
        actor,
        [
            ("catalog.edit_draft", review_revision)
            for review_revision in _permission_revisions([source_revision, revision])
        ],
    )
    current = _lock_current_assignment(
        assignment_id=assignment_id,
        expected_package_revision_id=source_revision.pk,
    )
    if revision.status != "PUBLISHED":
        raise ValidationError("مقصد انتقال باید نسخه منتشرشده دیگری باشد.")
    if GTINCurrentAssignment.objects.filter(package_revision=revision).exists():
        raise ValidationError("نسخه مقصد از قبل GTIN جاری دارد.")
    _ensure_no_pending(identifier=current.identifier, revision=revision, prior=current.assignment)
    request = GTINChangeRequest(action="REASSIGN", identifier=current.identifier, target_revision=revision, prior_assignment=current.assignment, requested_by=actor, reason=(reason or "").strip())
    request.full_clean()
    request.save()
    _event(request, "REQUESTED", actor, request.reason)
    return request


@transaction.atomic
def request_gtin_correction(*, assignment_id, new_gtin, requested_by, reason):
    actor = _actor(requested_by)
    snapshot = GTINCurrentAssignment.objects.select_related(
        "assignment", "package_revision__product_variant_revision"
    ).get(assignment_id=assignment_id)
    actor = require_catalog_permission(
        actor, "catalog.edit_draft",
        obj=snapshot.package_revision.product_variant_revision, lock=False,
    )
    source_revision = _lock_package_revision_context(
        [snapshot.package_revision_id]
    )[snapshot.package_revision_id]
    actor = require_catalog_permission(
        actor, "catalog.edit_draft", obj=source_revision.product_variant_revision
    )
    current = _lock_current_assignment(
        assignment_id=assignment_id,
        expected_package_revision_id=source_revision.pk,
    )
    identifier = _identifier(new_gtin, actor)
    if identifier.pk == current.identifier_id or GTINCurrentAssignment.objects.filter(identifier=identifier).exists():
        raise ValidationError("GTIN جدید یکسان با شناسه فعلی است یا در تخصیص دیگری فعال است.")
    _ensure_no_pending(identifier=identifier, revision=current.package_revision, prior=current.assignment)
    request = GTINChangeRequest(action="CORRECT", identifier=identifier, target_revision=current.package_revision, prior_assignment=current.assignment, requested_by=actor, reason=(reason or "").strip())
    request.full_clean()
    request.save()
    _event(request, "REQUESTED", actor, request.reason)
    return request


@transaction.atomic
def approve_gtin_change_request(*, request_id, reviewed_by, review_note=""):
    reviewer = _actor(reviewed_by)
    request = GTINChangeRequest.objects.select_for_update(of=("self",)).select_related(
        "identifier", "target_revision__product_variant_revision", "prior_assignment__package_revision__product_variant_revision"
    ).get(pk=request_id)
    if request.status != "PENDING":
        raise ValidationError("فقط درخواست در انتظار بررسی قابل تأیید است.")
    if request.requested_by_id == reviewer.pk:
        raise ValidationError("تأییدکننده باید با درخواست‌دهنده متفاوت باشد.")
    prior = request.prior_assignment
    revision_ids = []
    if request.target_revision_id:
        revision_ids.append(request.target_revision_id)
    if prior:
        revision_ids.append(prior.package_revision_id)
    locked_revisions = _lock_package_revision_context(revision_ids)
    if request.target_revision_id:
        request.target_revision = locked_revisions[request.target_revision_id]
    if prior:
        prior.package_revision = locked_revisions[prior.package_revision_id]
    review_revisions = _permission_revisions(list(locked_revisions.values()))
    require_catalog_permissions(
        reviewer,
        [
            (permission_code, review_revision)
            for review_revision in review_revisions
            for permission_code in ("catalog.review", "catalog.approve")
        ],
    )
    prior = request.prior_assignment
    current_filter = Q(pk__in=[])
    if prior:
        current_filter |= Q(assignment=prior)
    if request.action != "REVOKE":
        current_filter |= Q(package_revision=request.target_revision)
        current_filter |= Q(identifier=request.identifier)
    current_rows = list(
        GTINCurrentAssignment.objects.select_for_update(of=("self",))
        .filter(current_filter)
        .order_by("pk")
    )
    by_assignment = {row.assignment_id: row for row in current_rows}
    by_package_revision = {row.package_revision_id: row for row in current_rows}
    by_identifier = {row.identifier_id: row for row in current_rows}
    current = by_assignment.get(prior.pk) if prior else None
    if prior and current is None:
        raise ValidationError("تخصیص قبلی دیگر جاری نیست؛ درخواست قابل تأیید نیست.")

    if request.action != "REVOKE":
        if request.target_revision.status != "PUBLISHED":
            raise ValidationError("نسخه مقصد دیگر منتشرشده نیست.")
        target_current = by_package_revision.get(request.target_revision_id)
        if target_current and (current is None or target_current.pk != current.pk):
            raise ValidationError("نسخه مقصد اکنون GTIN جاری دیگری دارد.")
        identifier_current = by_identifier.get(request.identifier_id)
        if identifier_current and (current is None or identifier_current.pk != current.pk):
            raise ValidationError("این GTIN اکنون در تخصیص جاری دیگری استفاده شده است.")
        if request.action == "REASSIGN" and (current is None or current.identifier_id != request.identifier_id):
            raise ValidationError("تخصیص مبنای انتقال تغییر کرده یا دیگر جاری نیست.")
        if request.action == "CORRECT" and (current is None or current.package_revision_id != request.target_revision_id):
            raise ValidationError("تخصیص مبنای اصلاح تغییر کرده یا دیگر جاری نیست.")

    request.status = "APPROVED"
    request.reviewed_by = reviewer
    request.reviewed_at = timezone.now()
    request.review_note = (review_note or "").strip()
    request.save(update_fields=("status", "reviewed_by", "reviewed_at", "review_note"))

    if current:
        current.delete()
    if request.action != "REVOKE":
        assignment = GTINAssignment.objects.create(request=request, identifier=request.identifier, package_revision=request.target_revision, supersedes=prior)
        GTINCurrentAssignment.objects.create(identifier=request.identifier, package_revision=request.target_revision, assignment=assignment)
    _event(request, "APPROVED", reviewer, request.review_note)
    return request


@transaction.atomic
def reject_gtin_change_request(*, request_id, reviewed_by, review_note):
    reviewer = _actor(reviewed_by)
    request = GTINChangeRequest.objects.select_for_update(of=("self",)).select_related(
        "target_revision__product_variant_revision", "prior_assignment__package_revision__product_variant_revision"
    ).get(pk=request_id)
    if request.status != "PENDING":
        raise ValidationError("فقط درخواست در انتظار بررسی قابل رد است.")
    if request.requested_by_id == reviewer.pk:
        raise ValidationError("ردکننده باید با درخواست‌دهنده متفاوت باشد.")
    prior = request.prior_assignment
    revision_ids = []
    if request.target_revision_id:
        revision_ids.append(request.target_revision_id)
    if prior:
        revision_ids.append(prior.package_revision_id)
    locked_revisions = _lock_package_revision_context(revision_ids)
    if request.target_revision_id:
        request.target_revision = locked_revisions[request.target_revision_id]
    if prior:
        prior.package_revision = locked_revisions[prior.package_revision_id]
    require_catalog_permissions(
        reviewer,
        [
            ("catalog.review", review_revision)
            for review_revision in _permission_revisions(list(locked_revisions.values()))
        ],
    )
    request.status, request.reviewed_by, request.reviewed_at = "REJECTED", reviewer, timezone.now()
    request.review_note = (review_note or "").strip()
    request.save(update_fields=("status", "reviewed_by", "reviewed_at", "review_note"))
    _event(request, "REJECTED", reviewer, request.review_note)
    return request


@transaction.atomic
def cancel_gtin_change_request(*, request_id, requested_by):
    actor = _actor(requested_by)
    request = GTINChangeRequest.objects.select_for_update().get(pk=request_id)
    if request.status != "PENDING" or request.requested_by_id != actor.pk:
        raise ValidationError("فقط درخواست‌دهنده می‌تواند درخواست در انتظار بررسی را لغو کند.")
    request.status = "CANCELLED"
    request.save(update_fields=("status",))
    _event(request, "CANCELLED", actor)
    return request
