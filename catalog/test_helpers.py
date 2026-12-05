"""Governed test fixtures for already-published catalog references.

These helpers deliberately exercise the production review and publication services.
No test-only database bypass is provided.
"""
import uuid

from django.contrib.auth import get_user_model
from django.db import transaction

from catalog.models import (
    CatalogRole,
    CatalogRoleAssignment,
    CatalogPermission,
    CatalogRolePermission,
    CatalogScope,
    CatalogScopeType,
    CatalogReviewDecision,
    catalog_assignment_write,
    catalog_scope_write,
)
from catalog.services.publication import (
    create_catalog_publication_group,
    publish_catalog_publication_group,
)
from measurement.models import MeasurementDimension, MeasurementUnit
from catalog.models import SaleUnit
from measurement.services import create_measurement_unit, create_measurement_unit_revision, publish_measurement_unit_revision

from catalog.services.review import (
    decide_catalog_review,
    start_catalog_review,
    submit_catalog_revision,
)


def ensure_test_catalog_permissions():
    """Restore migration-seeded permission rows after TransactionTestCase flushes."""
    permission_codes = (
        "catalog.view", "catalog.edit_draft", "catalog.submit_review",
        "catalog.review", "catalog.approve", "catalog.publish",
        "catalog.merge_request", "catalog.merge_execute", "catalog.recover",
        "catalog.retire", "catalog.media_manage", "catalog.permission_manage",
        "catalog.audit_read",
    )
    with transaction.atomic():
        permissions = {
            code: CatalogPermission.objects.get_or_create(
                code=code, defaults={"label": code, "description": ""}
            )[0]
            for code in permission_codes
        }
        bundles = {
            CatalogRole.VIEWER: ("catalog.view",),
            CatalogRole.EDITOR: (
                "catalog.view", "catalog.edit_draft", "catalog.submit_review",
                "catalog.media_manage",
            ),
            CatalogRole.REVIEWER: ("catalog.view", "catalog.review", "catalog.approve"),
            CatalogRole.ADMIN: permission_codes,
        }
        for role, codes in bundles.items():
            for code in codes:
                CatalogRolePermission.objects.get_or_create(
                    role=role, permission=permissions[code]
                )


def ensure_test_sale_unit():
    """Return the canonical COUNT/ea SaleUnit, rebuilding it after transactional flushes."""
    dimension, _ = MeasurementDimension.objects.get_or_create(
        code="COUNT", defaults={"name": "شمارش"}
    )
    unit = MeasurementUnit.objects.filter(code="ea").first()
    if unit is None:
        unit = create_measurement_unit(
            dimension_id=dimension.pk, code="ea", name="عدد", symbol="ea",
            to_base_factor="1", is_base_unit=True,
        )
    elif unit.current_published_revision_id is None:
        revision = create_measurement_unit_revision(
            measurement_unit_id=unit.pk, name="عدد", symbol="ea", to_base_factor="1",
        )
        publish_measurement_unit_revision(revision_id=revision.pk)
        unit.refresh_from_db()
    if not unit.is_active:
        unit.is_active = True
        unit.save(update_fields=("is_active",))
    return SaleUnit.objects.get_or_create(
        measurement_unit=unit, defaults={"is_active": True}
    )[0]


def _fixture_governance_actors():
    """Create isolated editor, reviewer, and publisher actors for one fixture group."""
    ensure_test_catalog_permissions()
    User = get_user_model()
    suffix = uuid.uuid4().hex[:12]
    editor = User.objects.create_user(f"091{int(suffix[:8], 16) % 100000000:08d}", password="fixture-only")
    reviewer = User.objects.create_user(f"092{int(suffix[:8], 16) % 100000000:08d}", password="fixture-only")
    publisher = User.objects.create_user(f"093{int(suffix[:8], 16) % 100000000:08d}", password="fixture-only")

    scope = CatalogScope.objects.filter(scope_type=CatalogScopeType.GLOBAL).first()
    if scope is None:
        with catalog_scope_write():
            scope = CatalogScope.objects.create(scope_type=CatalogScopeType.GLOBAL)

    # TransactionTestCase fixtures run in autocommit mode; the PostgreSQL
    # transaction-local GUC must be set in the same transaction as the INSERTs.
    with transaction.atomic(), catalog_assignment_write():
        CatalogRoleAssignment.objects.create(user=editor, role=CatalogRole.EDITOR, scope=scope)
        CatalogRoleAssignment.objects.create(user=reviewer, role=CatalogRole.REVIEWER, scope=scope)
        CatalogRoleAssignment.objects.create(user=publisher, role=CatalogRole.ADMIN, scope=scope)
    return editor, reviewer, publisher


@transaction.atomic
def publish_revisions_for_test(revisions):
    """Publish one or more draft revisions using the real governed lifecycle."""
    revisions = list(revisions)
    if not revisions:
        raise ValueError("At least one revision is required.")
    if any(not revision.pk or revision.status != "DRAFT" for revision in revisions):
        raise ValueError("Every fixture revision must be a saved DRAFT.")

    editor, reviewer, publisher = _fixture_governance_actors()
    requests = []
    for revision in revisions:
        request = submit_catalog_revision(
            revision=revision,
            actor=editor,
            reason="Governed publication for isolated test fixture.",
        )
        start_catalog_review(request_id=request.pk, actor=reviewer)
        decide_catalog_review(
            request_id=request.pk,
            reviewer=reviewer,
            decision=CatalogReviewDecision.Decision.APPROVE,
            comment="Approved by isolated fixture reviewer.",
        )
        requests.append(request)

    group = create_catalog_publication_group(
        actor=publisher,
        review_request_ids=[request.pk for request in requests],
    )
    publish_catalog_publication_group(group_id=group.pk, actor=publisher)

    for revision in revisions:
        revision.refresh_from_db()
    return revisions


def publish_revision_for_test(revision):
    """Publish one fixture revision through review, approval, and a publication group."""
    return publish_revisions_for_test([revision])[0]
