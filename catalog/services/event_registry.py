from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class EventSpec:
    action: str
    event_type: str
    aggregate_types: frozenset[str]
    revision_types: frozenset[str]
    payload: dict[str, str]


_ID = "id"
_POSITIVE_ID = "positive_id"
_UUID = "uuid"
_TEXT = "text"
_BOOL = "bool"
_INT = "int"
_POSITIVE_INT = "positive_int"
_POSITIVE_INT_LIST = "positive_int_list"
_POSITIVE_INT_OR_STRING = "positive_int_or_string"
_ENUM_ROLE = "catalog_role"
_ENUM_SCOPE = "scope_type"
_ENUM_DECISION_SIDE = "decision_side"
_ENUM_REVIEW_STATUS = "review_status"
_ENUM_REVIEW_ACTION = "review_action"
_ENUM_IDENTITY_TYPE = "identity_type"


def _spec(action_code, event_type, aggregate_types, revision_types, **payload):
    return EventSpec(
        action=action_code,
        event_type=event_type,
        aggregate_types=frozenset(aggregate_types),
        revision_types=frozenset(revision_types) if revision_types else frozenset({""}),
        payload=payload,
    )


IDENTITY_AGGREGATES = frozenset({
    "catalog.category",
    "catalog.product",
    "catalog.productmodel",
    "catalog.productvariant",
    "catalog.attributedefinition",
    "catalog.attributechoice",
    "catalog.brand",
    "catalog.variantpackage",
    "catalog.productrelationship",
})

REVISION_TYPES = frozenset({
    "catalog.categoryrevision",
    "catalog.productrevision",
    "catalog.productmodelrevision",
    "catalog.productvariantrevision",
    "catalog.attributedefinitionrevision",
    "catalog.attributechoicerevision",
    "catalog.brandrevision",
    "catalog.variantpackagerevision",
    "catalog.productrelationshiprevision",
})


EVENT_SPECS = {
    (s.action, s.event_type): s
    for s in (
        _spec(
            "CATALOG_SCOPE_CREATED",
            "catalog.governance.scope_created.v1",
            {"catalog.catalogscope"}, set(),
            scope_id=_POSITIVE_ID, scope_type=_ENUM_SCOPE,
        ),
        _spec(
            "CATALOG_ROLE_GRANTED",
            "catalog.governance.role_granted.v1",
            {"catalog.catalogscope"}, set(),
            assignment_id=_POSITIVE_ID, user_id=_POSITIVE_ID,
            role=_ENUM_ROLE, scope_id=_POSITIVE_ID,
            grantor_user_id=_POSITIVE_ID, grantor_role=_ENUM_ROLE,
            authority_assignment_id=_POSITIVE_ID, authority_scope_id=_POSITIVE_ID,
        ),
        _spec(
            "CATALOG_ROLE_REVOKED",
            "catalog.governance.role_revoked.v1",
            {"catalog.catalogscope"}, set(),
            assignment_id=_POSITIVE_ID, user_id=_POSITIVE_ID,
            role=_ENUM_ROLE, scope_id=_POSITIVE_ID,
            revoker_user_id=_POSITIVE_ID, revoker_role=_ENUM_ROLE,
            authority_assignment_id=_POSITIVE_ID, authority_scope_id=_POSITIVE_ID,
        ),
        _spec(
            "CATALOG_ADMIN_BOOTSTRAPPED",
            "catalog.governance.admin_bootstrapped.v1",
            {"catalog.catalogscope"}, set(),
            assignment_id=_POSITIVE_ID, user_id=_POSITIVE_ID,
        ),
        _spec(
            "CATALOG_MEDIA_USAGE_ADDED",
            "catalog.media.usage_added.v1",
            IDENTITY_AGGREGATES, REVISION_TYPES,
            usage_id=_POSITIVE_ID, asset_id=_POSITIVE_INT_OR_STRING,
            derivative_id=_POSITIVE_INT_OR_STRING, usage_role=_TEXT,
            position=_POSITIVE_INT, is_primary=_BOOL,
        ),
        _spec(
            "CATALOG_MEDIA_USAGE_REMOVED",
            "catalog.media.usage_removed.v1",
            IDENTITY_AGGREGATES, REVISION_TYPES,
            usage_id=_POSITIVE_ID, asset_id=_POSITIVE_INT_OR_STRING,
            derivative_id=_POSITIVE_INT_OR_STRING,
        ),
        _spec(
            "PUBLICATION_GROUP_CREATED",
            "catalog.publication_group.created.v1",
            {"catalog.catalogpublicationgroup"}, set(),
            group_id=_POSITIVE_ID, group_public_id=_UUID,
            review_request_ids=_POSITIVE_INT_LIST,
        ),
        _spec(
            "REVISION_PUBLISHED",
            "catalog.revision.published.v1",
            IDENTITY_AGGREGATES, REVISION_TYPES,
            publication_group_id=_POSITIVE_ID,
            publication_group_public_id=_UUID,
            review_request_id=_POSITIVE_ID,
        ),
        _spec(
            "PUBLICATION_GROUP_PUBLISHED",
            "catalog.publication_group.published.v1",
            {"catalog.catalogpublicationgroup"}, set(),
            group_id=_POSITIVE_ID, group_public_id=_UUID,
            member_count=_INT, revision_ids=_POSITIVE_INT_LIST,
        ),
        _spec(
            "REVISION_SUBMITTED",
            "catalog.revision.submitted.v1",
            IDENTITY_AGGREGATES, REVISION_TYPES,
            review_request_id=_POSITIVE_ID,
            action=_ENUM_REVIEW_ACTION, required_approvals=_INT,
        ),
        _spec(
            "REVIEW_STARTED",
            "catalog.review.started.v1",
            IDENTITY_AGGREGATES, REVISION_TYPES | {""},
            review_request_id=_POSITIVE_ID,
        ),
        _spec(
            "REVIEW_APPROVE",
            "catalog.review.approve.v1",
            IDENTITY_AGGREGATES, REVISION_TYPES | {""},
            review_request_id=_POSITIVE_ID, decision_id=_POSITIVE_ID,
            status=_ENUM_REVIEW_STATUS, comment=_TEXT,
        ),
        _spec(
            "REVIEW_REJECT",
            "catalog.review.reject.v1",
            IDENTITY_AGGREGATES, REVISION_TYPES | {""},
            review_request_id=_POSITIVE_ID, decision_id=_POSITIVE_ID,
            status=_ENUM_REVIEW_STATUS, comment=_TEXT,
        ),
        _spec(
            "REVIEW_WITHDRAWN",
            "catalog.review.withdrawn.v1",
            IDENTITY_AGGREGATES, REVISION_TYPES | {""},
            review_request_id=_POSITIVE_ID,
        ),
        _spec(
            "PRODUCT_CATEGORY_TRANSFER_SUBMITTED",
            "catalog.product_category_transfer.submitted.v1",
            {"catalog.productcategorytransfer"}, set(),
            transfer_request_id=_POSITIVE_ID, product_id=_POSITIVE_ID,
            source_category_id=_POSITIVE_ID, target_category_id=_POSITIVE_ID,
            required_approvals=_INT,
        ),
        _spec(
            "PRODUCT_CATEGORY_TRANSFER_SOURCE_APPROVED",
            "catalog.product_category_transfer.source_approved.v1",
            {"catalog.productcategorytransfer"}, set(),
            transfer_request_id=_POSITIVE_ID, product_id=_POSITIVE_ID,
            source_category_id=_POSITIVE_ID, target_category_id=_POSITIVE_ID,
            decision_id=_POSITIVE_ID, reviewer_user_id=_POSITIVE_ID,
            authority_assignment_id=_POSITIVE_ID, authority_scope_id=_POSITIVE_ID,
            decision_side=_ENUM_DECISION_SIDE,
        ),
        _spec(
            "PRODUCT_CATEGORY_TRANSFER_TARGET_APPROVED",
            "catalog.product_category_transfer.target_approved.v1",
            {"catalog.productcategorytransfer"}, set(),
            transfer_request_id=_POSITIVE_ID, product_id=_POSITIVE_ID,
            source_category_id=_POSITIVE_ID, target_category_id=_POSITIVE_ID,
            decision_id=_POSITIVE_ID, reviewer_user_id=_POSITIVE_ID,
            authority_assignment_id=_POSITIVE_ID, authority_scope_id=_POSITIVE_ID,
            decision_side=_ENUM_DECISION_SIDE,
        ),
        _spec(
            "PRODUCT_CATEGORY_TRANSFER_REJECTED",
            "catalog.product_category_transfer.rejected.v1",
            {"catalog.productcategorytransfer"}, set(),
            transfer_request_id=_POSITIVE_ID, product_id=_POSITIVE_ID,
            source_category_id=_POSITIVE_ID, target_category_id=_POSITIVE_ID,
            decision_id=_POSITIVE_ID, reviewer_user_id=_POSITIVE_ID,
            authority_assignment_id=_POSITIVE_ID, authority_scope_id=_POSITIVE_ID,
            decision_side=_ENUM_DECISION_SIDE,
        ),
        _spec(
            "PRODUCT_CATEGORY_TRANSFER_COMMITTED",
            "catalog.product_category_transfer.committed.v1",
            {"catalog.productcategorytransfer"}, set(),
            transfer_request_id=_POSITIVE_ID, product_id=_POSITIVE_ID,
            source_category_id=_POSITIVE_ID, target_category_id=_POSITIVE_ID,
            source_decision_id=_POSITIVE_ID, target_decision_id=_POSITIVE_ID,
            source_reviewer_user_id=_POSITIVE_ID, target_reviewer_user_id=_POSITIVE_ID,
            source_authority_assignment_id=_POSITIVE_ID,
            target_authority_assignment_id=_POSITIVE_ID,
            submitter_user_id=_POSITIVE_ID, assignment_history_id=_POSITIVE_ID,
        ),
    )
}

for identity_type, aggregate in (
    ("product", "catalog.product"),
    ("product_model", "catalog.productmodel"),
    ("product_variant", "catalog.productvariant"),
):
    for verb, status_before, status_after in (
        ("retired", "ACTIVE", "RETIRED"),
        ("recovered", "RETIRED", "ACTIVE"),
    ):
        action = f"{identity_type.upper()}_{verb.upper()}"
        EVENT_SPECS[(action, f"catalog.{identity_type}.{verb}.v1")] = _spec(
            action,
            f"catalog.{identity_type}.{verb}.v1",
            {aggregate}, set(),
            review_request_id=_POSITIVE_ID,
            identity_type=_ENUM_IDENTITY_TYPE,
            identity_id=_POSITIVE_ID,
            before_status=_TEXT,
            after_status=_TEXT,
            request_id=_POSITIVE_ID,
            approved_by=_POSITIVE_INT_LIST,
        )
    for verb in ("retire", "recover"):
        action = f"{identity_type.upper()}_{verb.upper()}_SUBMITTED"
        EVENT_SPECS[(action, f"catalog.{identity_type}.{verb}.submitted.v1")] = _spec(
            action,
            f"catalog.{identity_type}.{verb}.submitted.v1",
            {aggregate}, set(),
            review_request_id=_POSITIVE_ID,
            identity_type=_ENUM_IDENTITY_TYPE,
            identity_id=_POSITIVE_ID,
            required_approvals=_INT,
        )


def _is_positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _matches(kind: str, value: Any) -> bool:
    if kind == _ID:
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == _POSITIVE_ID or kind == _POSITIVE_INT:
        return _is_positive_int(value)
    if kind == _POSITIVE_INT_OR_STRING:
        if _is_positive_int(value):
            return True
        if not isinstance(value, str) or not value.isascii():
            return False
        if value.isdecimal():
            return int(value) > 0
        import uuid
        try:
            uuid.UUID(value)
            return True
        except ValueError:
            return False
    if kind == _UUID:
        import uuid
        if isinstance(value, uuid.UUID):
            return True
        if not isinstance(value, str):
            return False
        try:
            uuid.UUID(value)
            return True
        except ValueError:
            return False
    if kind == _TEXT:
        return isinstance(value, str)
    if kind == _BOOL:
        return isinstance(value, bool)
    if kind == _INT:
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == _POSITIVE_INT_LIST:
        return isinstance(value, list) and all(_is_positive_int(v) for v in value)
    if kind == _ENUM_ROLE:
        return value in {"CATALOG_ADMIN", "CATALOG_EDITOR", "CATALOG_REVIEWER", "CATALOG_VIEWER"}
    if kind == _ENUM_SCOPE:
        return value in {"GLOBAL", "CATEGORY", "ENTITY"}
    if kind == _ENUM_DECISION_SIDE:
        return value in {"SOURCE", "TARGET"}
    if kind == _ENUM_REVIEW_STATUS:
        return value in {"IN_REVIEW", "APPROVED", "APPLIED", "REJECTED"}
    if kind == _ENUM_REVIEW_ACTION:
        return value in {"PUBLISH", "MERGE"}
    if kind == _ENUM_IDENTITY_TYPE:
        return value in {"catalog.product", "catalog.productmodel", "catalog.productvariant"}
    raise AssertionError(f"unknown registry type: {kind}")


def get_event_spec(*, action: str, event_type: str) -> EventSpec:
    try:
        return EVENT_SPECS[(action, event_type)]
    except KeyError as exc:
        raise ValueError("unknown Catalog action/event pair") from exc


def validate_event_contract(
    *,
    action: str,
    event_type: str,
    entity_type: str,
    revision_type: str,
    payload: Any,
) -> EventSpec:
    spec = get_event_spec(action=action, event_type=event_type)
    if entity_type not in spec.aggregate_types:
        raise ValueError("Catalog event aggregate type is not allowed for this action/event pair.")
    if revision_type not in spec.revision_types:
        raise ValueError("Catalog event revision type is not allowed for this action/event pair.")
    if not isinstance(payload, dict):
        raise ValueError("Catalog event payload must be a JSON object.")
    expected = set(spec.payload)
    actual = set(payload)
    if actual != expected:
        raise ValueError("Catalog event payload keys do not match the closed registry.")
    for key, kind in spec.payload.items():
        if not _matches(kind, payload[key]):
            raise ValueError(f"Catalog event payload field {key!r} has an invalid type/value.")
    return spec
