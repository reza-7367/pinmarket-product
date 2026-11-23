from django.conf import settings
from django.db import migrations, models
from django.db.models import Q
import django.db.models.deletion


def reject_legacy_revision_lifecycle_requests(apps, schema_editor):
    Request = apps.get_model("catalog", "CatalogReviewRequest")
    legacy = Request.objects.filter(action__in=("RETIRE", "RECOVER")).filter(
        Q(category_revision__isnull=False)
        | Q(product_revision__isnull=False)
        | Q(product_model_revision__isnull=False)
        | Q(product_variant_revision__isnull=False)
        | Q(attribute_definition_revision__isnull=False)
        | Q(attribute_choice_revision__isnull=False)
        | Q(brand_revision__isnull=False)
        | Q(variant_package_revision__isnull=False)
        | Q(product_relationship_revision__isnull=False)
    )
    ids = list(legacy.order_by("pk").values_list("pk", flat=True)[:20])
    if ids:
        raise RuntimeError(
            "Resolve legacy RETIRE/RECOVER requests targeting revisions before "
            f"applying identity lifecycle migration. Request IDs (first 20): {ids}"
        )

def refuse_reverse_with_lifecycle_requests(apps, schema_editor):
    Request = apps.get_model("catalog", "CatalogReviewRequest")
    lifecycle_requests = Request.objects.filter(
        Q(product_identity__isnull=False)
        | Q(product_model_identity__isnull=False)
        | Q(product_variant_identity__isnull=False)
    )
    ids = list(lifecycle_requests.order_by("pk").values_list("pk", flat=True)[:20])
    if ids:
        raise RuntimeError(
            "Cannot reverse Catalog identity lifecycle migration while lifecycle "
            f"review history exists. Request IDs (first 20): {ids}"
        )


FORWARD_SQL = r"""

CREATE OR REPLACE FUNCTION catalog_review_request_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    approval_total integer;
    has_rejection boolean;
    v_lifecycle_request_id text;
    v_identity_status varchar(8);
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Catalog review requests cannot be deleted';
    END IF;

    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'SUBMITTED' OR NEW.decided_at IS NOT NULL OR NEW.published_at IS NOT NULL THEN
            RAISE EXCEPTION 'Catalog review requests must start as SUBMITTED';
        END IF;

        IF NEW.product_identity_id IS NOT NULL
           OR NEW.product_model_identity_id IS NOT NULL
           OR NEW.product_variant_identity_id IS NOT NULL THEN
            IF NEW.action NOT IN ('RETIRE', 'RECOVER') OR NEW.required_approvals <> 2 THEN
                RAISE EXCEPTION 'Identity lifecycle requests require RETIRE/RECOVER and two approvals';
            END IF;
            IF NEW.product_identity_id IS NOT NULL THEN
                SELECT lifecycle_status INTO v_identity_status FROM catalog_product WHERE id = NEW.product_identity_id;
            ELSIF NEW.product_model_identity_id IS NOT NULL THEN
                SELECT lifecycle_status INTO v_identity_status FROM catalog_productmodel WHERE id = NEW.product_model_identity_id;
            ELSE
                SELECT lifecycle_status INTO v_identity_status FROM catalog_productvariant WHERE id = NEW.product_variant_identity_id;
            END IF;
            IF (NEW.action = 'RETIRE' AND v_identity_status <> 'ACTIVE')
               OR (NEW.action = 'RECOVER' AND v_identity_status <> 'RETIRED') THEN
                RAISE EXCEPTION 'Identity state does not match requested lifecycle action';
            END IF;
        ELSE
            IF NEW.action NOT IN ('PUBLISH', 'MERGE') THEN
                RAISE EXCEPTION 'RETIRE and RECOVER require an identity target';
            END IF;
            IF NEW.category_revision_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM catalog_categoryrevision WHERE id = NEW.category_revision_id AND status = 'DRAFT') THEN
                RAISE EXCEPTION 'Catalog review target must be a draft revision';
            END IF;
            IF NEW.product_revision_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM catalog_productrevision WHERE id = NEW.product_revision_id AND status = 'DRAFT') THEN
                RAISE EXCEPTION 'Catalog review target must be a draft revision';
            END IF;
            IF NEW.product_model_revision_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM catalog_productmodelrevision WHERE id = NEW.product_model_revision_id AND status = 'DRAFT') THEN
                RAISE EXCEPTION 'Catalog review target must be a draft revision';
            END IF;
            IF NEW.product_variant_revision_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM catalog_productvariantrevision WHERE id = NEW.product_variant_revision_id AND status = 'DRAFT') THEN
                RAISE EXCEPTION 'Catalog review target must be a draft revision';
            END IF;
            IF NEW.attribute_definition_revision_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM catalog_attributedefinitionrevision WHERE id = NEW.attribute_definition_revision_id AND status = 'DRAFT') THEN
                RAISE EXCEPTION 'Catalog review target must be a draft revision';
            END IF;
            IF NEW.attribute_choice_revision_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM catalog_attributechoicerevision WHERE id = NEW.attribute_choice_revision_id AND status = 'DRAFT') THEN
                RAISE EXCEPTION 'Catalog review target must be a draft revision';
            END IF;
            IF NEW.brand_revision_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM catalog_brandrevision WHERE id = NEW.brand_revision_id AND status = 'DRAFT') THEN
                RAISE EXCEPTION 'Catalog review target must be a draft revision';
            END IF;
            IF NEW.variant_package_revision_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM catalog_variantpackagerevision WHERE id = NEW.variant_package_revision_id AND status = 'DRAFT') THEN
                RAISE EXCEPTION 'Catalog review target must be a draft revision';
            END IF;
            IF NEW.product_relationship_revision_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM catalog_productrelationshiprevision WHERE id = NEW.product_relationship_revision_id AND status = 'DRAFT') THEN
                RAISE EXCEPTION 'Catalog review target must be a draft relationship revision';
            END IF;
        END IF;
        RETURN NEW;
    END IF;

    IF NEW.submitter_id IS DISTINCT FROM OLD.submitter_id
       OR NEW.action IS DISTINCT FROM OLD.action
       OR NEW.reason IS DISTINCT FROM OLD.reason
       OR NEW.required_approvals IS DISTINCT FROM OLD.required_approvals
       OR NEW.submitted_at IS DISTINCT FROM OLD.submitted_at
       OR NEW.category_revision_id IS DISTINCT FROM OLD.category_revision_id
       OR NEW.product_revision_id IS DISTINCT FROM OLD.product_revision_id
       OR NEW.product_model_revision_id IS DISTINCT FROM OLD.product_model_revision_id
       OR NEW.product_variant_revision_id IS DISTINCT FROM OLD.product_variant_revision_id
       OR NEW.attribute_definition_revision_id IS DISTINCT FROM OLD.attribute_definition_revision_id
       OR NEW.attribute_choice_revision_id IS DISTINCT FROM OLD.attribute_choice_revision_id
       OR NEW.brand_revision_id IS DISTINCT FROM OLD.brand_revision_id
       OR NEW.variant_package_revision_id IS DISTINCT FROM OLD.variant_package_revision_id
       OR NEW.product_relationship_revision_id IS DISTINCT FROM OLD.product_relationship_revision_id
       OR NEW.product_identity_id IS DISTINCT FROM OLD.product_identity_id
       OR NEW.product_model_identity_id IS DISTINCT FROM OLD.product_model_identity_id
       OR NEW.product_variant_identity_id IS DISTINCT FROM OLD.product_variant_identity_id
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'Catalog review request identity is immutable';
    END IF;

    IF OLD.status = 'SUBMITTED' AND NEW.status IN ('IN_REVIEW', 'WITHDRAWN') THEN
        IF NEW.status = 'WITHDRAWN' AND NEW.decided_at IS NULL THEN
            RAISE EXCEPTION 'Withdrawn request requires decided_at';
        END IF;
        RETURN NEW;
    ELSIF OLD.status = 'IN_REVIEW' AND NEW.status IN ('APPROVED', 'REJECTED', 'WITHDRAWN') THEN
        IF NEW.decided_at IS NULL THEN
            RAISE EXCEPTION 'Resolved request requires decided_at';
        END IF;
        SELECT COUNT(*) INTO approval_total FROM catalog_catalogreviewdecision
         WHERE request_id = OLD.id AND decision = 'APPROVE';
        SELECT EXISTS(SELECT 1 FROM catalog_catalogreviewdecision
         WHERE request_id = OLD.id AND decision = 'REJECT') INTO has_rejection;
        IF NEW.status = 'APPROVED' AND approval_total < OLD.required_approvals THEN
            RAISE EXCEPTION 'Insufficient independent approvals';
        END IF;
        IF NEW.status = 'REJECTED' AND NOT has_rejection THEN
            RAISE EXCEPTION 'Rejected request requires a rejection decision';
        END IF;
        RETURN NEW;
    ELSIF OLD.status = 'APPROVED' AND NEW.status = 'PUBLISHED' THEN
        IF NEW.published_at IS NULL OR NEW.decided_at IS DISTINCT FROM OLD.decided_at
           OR OLD.action <> 'PUBLISH' THEN
            RAISE EXCEPTION 'Only approved PUBLISH requests can become PUBLISHED';
        END IF;
        RETURN NEW;
    ELSIF OLD.status = 'APPROVED' AND NEW.status = 'APPLIED' THEN
        v_lifecycle_request_id := current_setting('pinmarket.catalog_lifecycle_request_id', true);
        IF v_lifecycle_request_id IS DISTINCT FROM OLD.id::text
           OR OLD.action NOT IN ('RETIRE', 'RECOVER')
           OR OLD.required_approvals <> 2
           OR NEW.published_at IS NOT NULL
           OR NEW.decided_at IS DISTINCT FROM OLD.decided_at THEN
            RAISE EXCEPTION 'APPLIED requires the exact approved identity lifecycle request context';
        END IF;
        SELECT COUNT(*) INTO approval_total FROM catalog_catalogreviewdecision
         WHERE request_id = OLD.id AND decision = 'APPROVE';
        IF approval_total < 2 THEN
            RAISE EXCEPTION 'Identity lifecycle application requires two independent approvals';
        END IF;
        IF OLD.product_identity_id IS NOT NULL THEN
            SELECT lifecycle_status INTO v_identity_status FROM catalog_product WHERE id = OLD.product_identity_id;
        ELSIF OLD.product_model_identity_id IS NOT NULL THEN
            SELECT lifecycle_status INTO v_identity_status FROM catalog_productmodel WHERE id = OLD.product_model_identity_id;
        ELSIF OLD.product_variant_identity_id IS NOT NULL THEN
            SELECT lifecycle_status INTO v_identity_status FROM catalog_productvariant WHERE id = OLD.product_variant_identity_id;
        ELSE
            RAISE EXCEPTION 'APPLIED is only valid for identity lifecycle requests';
        END IF;
        IF (OLD.action = 'RETIRE' AND v_identity_status <> 'RETIRED')
           OR (OLD.action = 'RECOVER' AND v_identity_status <> 'ACTIVE') THEN
            RAISE EXCEPTION 'Identity target has not reached the requested lifecycle state';
        END IF;
        RETURN NEW;
    END IF;

    RAISE EXCEPTION 'Invalid Catalog review request state transition: % -> %', OLD.status, NEW.status;
END;
$$;

CREATE OR REPLACE FUNCTION catalog_review_decision_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    request_status varchar(12);
    v_submitter_id bigint;
    v_creator_id bigint;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'Catalog review decisions are append-only';
    END IF;
    SELECT r.status, r.submitter_id INTO request_status, v_submitter_id
      FROM catalog_catalogreviewrequest r WHERE r.id = NEW.request_id FOR UPDATE;
    IF request_status IS DISTINCT FROM 'IN_REVIEW' THEN
        RAISE EXCEPTION 'Review decisions require an IN_REVIEW request';
    END IF;
    IF NEW.reviewer_id = v_submitter_id THEN
        RAISE EXCEPTION 'Submitter cannot review or approve own request';
    END IF;
    SELECT COALESCE(
        (SELECT cr.created_by_id FROM catalog_catalogreviewrequest rq JOIN catalog_categoryrevision cr ON cr.id = rq.category_revision_id WHERE rq.id = NEW.request_id),
        (SELECT pr.created_by_id FROM catalog_catalogreviewrequest rq JOIN catalog_productrevision pr ON pr.id = rq.product_revision_id WHERE rq.id = NEW.request_id),
        (SELECT mr.created_by_id FROM catalog_catalogreviewrequest rq JOIN catalog_productmodelrevision mr ON mr.id = rq.product_model_revision_id WHERE rq.id = NEW.request_id),
        (SELECT vr.created_by_id FROM catalog_catalogreviewrequest rq JOIN catalog_productvariantrevision vr ON vr.id = rq.product_variant_revision_id WHERE rq.id = NEW.request_id),
        (SELECT ar.created_by_id FROM catalog_catalogreviewrequest rq JOIN catalog_attributedefinitionrevision ar ON ar.id = rq.attribute_definition_revision_id WHERE rq.id = NEW.request_id),
        (SELECT acr.created_by_id FROM catalog_catalogreviewrequest rq JOIN catalog_attributechoicerevision acr ON acr.id = rq.attribute_choice_revision_id WHERE rq.id = NEW.request_id),
        (SELECT br.created_by_id FROM catalog_catalogreviewrequest rq JOIN catalog_brandrevision br ON br.id = rq.brand_revision_id WHERE rq.id = NEW.request_id),
        (SELECT vpr.created_by_id FROM catalog_catalogreviewrequest rq JOIN catalog_variantpackagerevision vpr ON vpr.id = rq.variant_package_revision_id WHERE rq.id = NEW.request_id),
        (SELECT prr.created_by_id FROM catalog_catalogreviewrequest rq JOIN catalog_productrelationshiprevision prr ON prr.id = rq.product_relationship_revision_id WHERE rq.id = NEW.request_id),
        (SELECT p.created_by_id FROM catalog_catalogreviewrequest rq JOIN catalog_product p ON p.id = rq.product_identity_id WHERE rq.id = NEW.request_id),
        (SELECT pm.created_by_id FROM catalog_catalogreviewrequest rq JOIN catalog_productmodel pm ON pm.id = rq.product_model_identity_id WHERE rq.id = NEW.request_id),
        (SELECT pv.created_by_id FROM catalog_catalogreviewrequest rq JOIN catalog_productvariant pv ON pv.id = rq.product_variant_identity_id WHERE rq.id = NEW.request_id)
    ) INTO v_creator_id;
    IF NEW.reviewer_id = v_creator_id THEN
        RAISE EXCEPTION 'Catalog identity/revision creator cannot review or approve own change';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION catalog_identity_lifecycle_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    v_request_id text;
    v_action varchar(12);
    v_request_status varchar(12);
    v_required_approvals integer;
    v_target_id bigint;
    v_approval_count integer;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Catalog Product identities are retained permanently';
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF TG_TABLE_NAME = 'catalog_productmodel' THEN
            IF NEW.product_id IS DISTINCT FROM OLD.product_id THEN
                RAISE EXCEPTION 'ProductModel parent Product identity is immutable';
            END IF;

        ELSIF TG_TABLE_NAME = 'catalog_productvariant' THEN
            IF NEW.product_id IS DISTINCT FROM OLD.product_id
               OR NEW.product_model_id IS DISTINCT FROM OLD.product_model_id
               OR NEW.sale_unit_id IS DISTINCT FROM OLD.sale_unit_id THEN
                RAISE EXCEPTION 'ProductVariant parent identities and sale unit are immutable';
            END IF;
        END IF;
    END IF;

    IF TG_OP = 'INSERT' THEN
        IF NEW.lifecycle_status <> 'ACTIVE'
           OR NEW.lifecycle_changed_at IS NOT NULL
           OR NEW.lifecycle_changed_by_id IS NOT NULL THEN
            RAISE EXCEPTION 'Catalog identities must be created ACTIVE without lifecycle metadata';
        END IF;
        IF TG_TABLE_NAME = 'catalog_productmodel' THEN
            PERFORM 1 FROM catalog_product
             WHERE id = NEW.product_id AND lifecycle_status = 'ACTIVE'
             FOR UPDATE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Cannot create a ProductModel under an inactive Product';
            END IF;
        ELSIF TG_TABLE_NAME = 'catalog_productvariant' THEN
            PERFORM 1 FROM catalog_product
             WHERE id = NEW.product_id AND lifecycle_status = 'ACTIVE'
             FOR UPDATE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Cannot create a ProductVariant under an inactive Product';
            END IF;
            IF NEW.product_model_id IS NOT NULL THEN
                PERFORM 1 FROM catalog_productmodel
                 WHERE id = NEW.product_model_id
                   AND product_id = NEW.product_id
                   AND lifecycle_status = 'ACTIVE'
                 FOR UPDATE;
                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Cannot create a ProductVariant under an inactive or mismatched ProductModel';
                END IF;
            END IF;
        END IF;
        RETURN NEW;
    END IF;

    IF NEW.lifecycle_status IS NOT DISTINCT FROM OLD.lifecycle_status THEN
        IF NEW.lifecycle_changed_at IS DISTINCT FROM OLD.lifecycle_changed_at
           OR NEW.lifecycle_changed_by_id IS DISTINCT FROM OLD.lifecycle_changed_by_id THEN
            RAISE EXCEPTION 'Lifecycle metadata can only change with a lifecycle status transition';
        END IF;
        RETURN NEW;
    END IF;

    v_request_id := current_setting('pinmarket.catalog_lifecycle_request_id', true);
    IF v_request_id IS NULL OR v_request_id = '' THEN
        RAISE EXCEPTION 'Catalog identity lifecycle transitions require a governed request context';
    END IF;

    IF TG_TABLE_NAME = 'catalog_product' THEN
        SELECT action, status, required_approvals, product_identity_id
          INTO v_action, v_request_status, v_required_approvals, v_target_id
          FROM catalog_catalogreviewrequest WHERE id = v_request_id::bigint;
    ELSIF TG_TABLE_NAME = 'catalog_productmodel' THEN
        SELECT action, status, required_approvals, product_model_identity_id
          INTO v_action, v_request_status, v_required_approvals, v_target_id
          FROM catalog_catalogreviewrequest WHERE id = v_request_id::bigint;
    ELSIF TG_TABLE_NAME = 'catalog_productvariant' THEN
        SELECT action, status, required_approvals, product_variant_identity_id
          INTO v_action, v_request_status, v_required_approvals, v_target_id
          FROM catalog_catalogreviewrequest WHERE id = v_request_id::bigint;
    ELSE
        RAISE EXCEPTION 'Unregistered Catalog identity table: %', TG_TABLE_NAME;
    END IF;

    IF v_target_id IS DISTINCT FROM OLD.id
       OR v_request_status IS DISTINCT FROM 'APPROVED'
       OR v_required_approvals <> 2
       OR (NEW.lifecycle_status = 'RETIRED' AND v_action <> 'RETIRE')
       OR (NEW.lifecycle_status = 'ACTIVE' AND v_action <> 'RECOVER')
       OR NEW.lifecycle_status NOT IN ('ACTIVE', 'RETIRED')
       OR OLD.lifecycle_status = NEW.lifecycle_status
       OR NEW.lifecycle_changed_at IS NULL
       OR NEW.lifecycle_changed_at IS NOT DISTINCT FROM OLD.lifecycle_changed_at
       OR NEW.lifecycle_changed_by_id IS NULL THEN
        RAISE EXCEPTION 'Lifecycle transition does not match its exact approved request';
    END IF;

    SELECT COUNT(*) INTO v_approval_count
      FROM catalog_catalogreviewdecision
     WHERE request_id = v_request_id::bigint
       AND decision = 'APPROVE'
       AND reviewer_id <> (SELECT submitter_id FROM catalog_catalogreviewrequest WHERE id = v_request_id::bigint)
       AND (NEW.created_by_id IS NULL OR reviewer_id <> NEW.created_by_id);
    IF v_approval_count < 2 THEN
        RAISE EXCEPTION 'Lifecycle transition requires two independent non-creator approvals';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM catalog_catalogreviewdecision
         WHERE request_id = v_request_id::bigint
           AND decision = 'APPROVE'
           AND reviewer_id = NEW.lifecycle_changed_by_id
    ) THEN
        RAISE EXCEPTION 'Lifecycle actor must be one of the approved reviewers';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION catalog_revision_identity_lifecycle_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    v_product_id bigint;
    v_model_id bigint;
    v_variant_id bigint;
    v_product_status varchar(8);
    v_model_status varchar(8);
    v_variant_status varchar(8);
BEGIN
    IF TG_TABLE_NAME = 'catalog_productrevision' THEN
        v_product_id := NEW.product_id;
        PERFORM 1 FROM catalog_product WHERE id = v_product_id FOR UPDATE;
        SELECT lifecycle_status INTO v_product_status
          FROM catalog_product WHERE id = v_product_id;
        IF v_product_status IS DISTINCT FROM 'ACTIVE' THEN
            RAISE EXCEPTION 'Product revisions require an ACTIVE Product identity';
        END IF;

    ELSIF TG_TABLE_NAME = 'catalog_productmodelrevision' THEN
        v_model_id := NEW.product_model_id;
        SELECT product_id INTO v_product_id FROM catalog_productmodel WHERE id = v_model_id;
        PERFORM 1 FROM catalog_product WHERE id = v_product_id FOR UPDATE;
        PERFORM 1 FROM catalog_productmodel WHERE id = v_model_id FOR UPDATE;
        SELECT p.lifecycle_status, m.lifecycle_status
          INTO v_product_status, v_model_status
          FROM catalog_productmodel m
          JOIN catalog_product p ON p.id = m.product_id
         WHERE m.id = v_model_id;
        IF v_product_status IS DISTINCT FROM 'ACTIVE'
           OR v_model_status IS DISTINCT FROM 'ACTIVE' THEN
            RAISE EXCEPTION 'ProductModel revisions require an effectively ACTIVE ProductModel';
        END IF;

    ELSIF TG_TABLE_NAME = 'catalog_productvariantrevision' THEN
        v_variant_id := NEW.product_variant_id;
        SELECT product_id, product_model_id
          INTO v_product_id, v_model_id
          FROM catalog_productvariant WHERE id = v_variant_id;
        PERFORM 1 FROM catalog_product WHERE id = v_product_id FOR UPDATE;
        IF v_model_id IS NOT NULL THEN
            PERFORM 1 FROM catalog_productmodel WHERE id = v_model_id FOR UPDATE;
        END IF;
        PERFORM 1 FROM catalog_productvariant WHERE id = v_variant_id FOR UPDATE;
        SELECT p.lifecycle_status, m.lifecycle_status, v.lifecycle_status
          INTO v_product_status, v_model_status, v_variant_status
          FROM catalog_productvariant v
          JOIN catalog_product p ON p.id = v.product_id
          LEFT JOIN catalog_productmodel m ON m.id = v.product_model_id
         WHERE v.id = v_variant_id;
        IF v_product_status IS DISTINCT FROM 'ACTIVE'
           OR v_variant_status IS DISTINCT FROM 'ACTIVE'
           OR (v_model_id IS NOT NULL AND v_model_status IS DISTINCT FROM 'ACTIVE') THEN
            RAISE EXCEPTION 'ProductVariant revisions require an effectively ACTIVE ProductVariant';
        END IF;

    ELSIF TG_TABLE_NAME = 'catalog_productrelationshiprevision' THEN
        -- Lock the complete endpoint ancestry in global Product -> Model -> Variant order.
        PERFORM 1 FROM catalog_product
         WHERE id IN (
             SELECT NEW.source_product_id WHERE NEW.source_product_id IS NOT NULL
             UNION SELECT NEW.target_product_id WHERE NEW.target_product_id IS NOT NULL
             UNION SELECT product_id FROM catalog_productmodel
                    WHERE id IN (NEW.source_product_model_id, NEW.target_product_model_id)
             UNION SELECT product_id FROM catalog_productvariant
                    WHERE id IN (NEW.source_product_variant_id, NEW.target_product_variant_id)
         ) ORDER BY id FOR UPDATE;
        PERFORM 1 FROM catalog_productmodel
         WHERE id IN (
             SELECT NEW.source_product_model_id WHERE NEW.source_product_model_id IS NOT NULL
             UNION SELECT NEW.target_product_model_id WHERE NEW.target_product_model_id IS NOT NULL
             UNION SELECT product_model_id FROM catalog_productvariant
                    WHERE id IN (NEW.source_product_variant_id, NEW.target_product_variant_id)
                    AND product_model_id IS NOT NULL
         ) ORDER BY id FOR UPDATE;
        PERFORM 1 FROM catalog_productvariant
         WHERE id IN (NEW.source_product_variant_id, NEW.target_product_variant_id)
         ORDER BY id FOR UPDATE;

        IF NEW.source_product_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM catalog_product p
             WHERE p.id = NEW.source_product_id AND p.lifecycle_status = 'ACTIVE'
        ) THEN RAISE EXCEPTION 'Source Product endpoint is retired'; END IF;
        IF NEW.source_product_model_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM catalog_productmodel m
            JOIN catalog_product p ON p.id = m.product_id
             WHERE m.id = NEW.source_product_model_id
               AND m.lifecycle_status = 'ACTIVE' AND p.lifecycle_status = 'ACTIVE'
        ) THEN RAISE EXCEPTION 'Source ProductModel endpoint is effectively retired'; END IF;
        IF NEW.source_product_variant_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM catalog_productvariant v
            JOIN catalog_product p ON p.id = v.product_id
            LEFT JOIN catalog_productmodel m ON m.id = v.product_model_id
             WHERE v.id = NEW.source_product_variant_id
               AND v.lifecycle_status = 'ACTIVE' AND p.lifecycle_status = 'ACTIVE'
               AND (v.product_model_id IS NULL OR m.lifecycle_status = 'ACTIVE')
        ) THEN RAISE EXCEPTION 'Source ProductVariant endpoint is effectively retired'; END IF;

        IF NEW.target_product_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM catalog_product p
             WHERE p.id = NEW.target_product_id AND p.lifecycle_status = 'ACTIVE'
        ) THEN RAISE EXCEPTION 'Target Product endpoint is retired'; END IF;
        IF NEW.target_product_model_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM catalog_productmodel m
            JOIN catalog_product p ON p.id = m.product_id
             WHERE m.id = NEW.target_product_model_id
               AND m.lifecycle_status = 'ACTIVE' AND p.lifecycle_status = 'ACTIVE'
        ) THEN RAISE EXCEPTION 'Target ProductModel endpoint is effectively retired'; END IF;
        IF NEW.target_product_variant_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM catalog_productvariant v
            JOIN catalog_product p ON p.id = v.product_id
            LEFT JOIN catalog_productmodel m ON m.id = v.product_model_id
             WHERE v.id = NEW.target_product_variant_id
               AND v.lifecycle_status = 'ACTIVE' AND p.lifecycle_status = 'ACTIVE'
               AND (v.product_model_id IS NULL OR m.lifecycle_status = 'ACTIVE')
        ) THEN RAISE EXCEPTION 'Target ProductVariant endpoint is effectively retired'; END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER catalog_00_productrevision_lifecycle_guard
BEFORE INSERT OR UPDATE ON catalog_productrevision
FOR EACH ROW EXECUTE FUNCTION catalog_revision_identity_lifecycle_guard_fn();
CREATE TRIGGER catalog_00_productmodelrevision_lifecycle_guard
BEFORE INSERT OR UPDATE ON catalog_productmodelrevision
FOR EACH ROW EXECUTE FUNCTION catalog_revision_identity_lifecycle_guard_fn();
CREATE TRIGGER catalog_00_productvariantrevision_lifecycle_guard
BEFORE INSERT OR UPDATE ON catalog_productvariantrevision
FOR EACH ROW EXECUTE FUNCTION catalog_revision_identity_lifecycle_guard_fn();
CREATE TRIGGER catalog_00_productrelationshiprevision_lifecycle_guard
BEFORE INSERT OR UPDATE ON catalog_productrelationshiprevision
FOR EACH ROW EXECUTE FUNCTION catalog_revision_identity_lifecycle_guard_fn();

CREATE TRIGGER catalog_product_lifecycle_guard
BEFORE INSERT OR UPDATE OR DELETE
ON catalog_product FOR EACH ROW EXECUTE FUNCTION catalog_identity_lifecycle_guard_fn();
CREATE TRIGGER catalog_productmodel_lifecycle_guard
BEFORE INSERT OR UPDATE OR DELETE
ON catalog_productmodel FOR EACH ROW EXECUTE FUNCTION catalog_identity_lifecycle_guard_fn();
CREATE TRIGGER catalog_productvariant_lifecycle_guard
BEFORE INSERT OR UPDATE OR DELETE
ON catalog_productvariant FOR EACH ROW EXECUTE FUNCTION catalog_identity_lifecycle_guard_fn();

"""

REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS catalog_00_productrelationshiprevision_lifecycle_guard ON catalog_productrelationshiprevision;
DROP TRIGGER IF EXISTS catalog_00_productvariantrevision_lifecycle_guard ON catalog_productvariantrevision;
DROP TRIGGER IF EXISTS catalog_00_productmodelrevision_lifecycle_guard ON catalog_productmodelrevision;
DROP TRIGGER IF EXISTS catalog_00_productrevision_lifecycle_guard ON catalog_productrevision;
DROP FUNCTION IF EXISTS catalog_revision_identity_lifecycle_guard_fn();
DROP TRIGGER IF EXISTS catalog_productvariant_lifecycle_guard ON catalog_productvariant;
DROP TRIGGER IF EXISTS catalog_productmodel_lifecycle_guard ON catalog_productmodel;
DROP TRIGGER IF EXISTS catalog_product_lifecycle_guard ON catalog_product;
DROP FUNCTION IF EXISTS catalog_identity_lifecycle_guard_fn();
DROP TRIGGER IF EXISTS catalog_review_decision_guard ON catalog_catalogreviewdecision;
DROP TRIGGER IF EXISTS catalog_review_request_guard ON catalog_catalogreviewrequest;

CREATE OR REPLACE FUNCTION catalog_review_request_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    approval_total integer;
    has_rejection boolean;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Catalog review requests cannot be deleted';
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'SUBMITTED' OR NEW.decided_at IS NOT NULL OR NEW.published_at IS NOT NULL THEN
            RAISE EXCEPTION 'Catalog review requests must start as SUBMITTED';
        END IF;
        IF NEW.category_revision_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM catalog_categoryrevision WHERE id = NEW.category_revision_id AND status = 'DRAFT') THEN
            RAISE EXCEPTION 'Catalog review target must be a draft revision';
        END IF;
        IF NEW.product_revision_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM catalog_productrevision WHERE id = NEW.product_revision_id AND status = 'DRAFT') THEN
            RAISE EXCEPTION 'Catalog review target must be a draft revision';
        END IF;
        IF NEW.product_model_revision_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM catalog_productmodelrevision WHERE id = NEW.product_model_revision_id AND status = 'DRAFT') THEN
            RAISE EXCEPTION 'Catalog review target must be a draft revision';
        END IF;
        IF NEW.product_variant_revision_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM catalog_productvariantrevision WHERE id = NEW.product_variant_revision_id AND status = 'DRAFT') THEN
            RAISE EXCEPTION 'Catalog review target must be a draft revision';
        END IF;
        IF NEW.attribute_definition_revision_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM catalog_attributedefinitionrevision WHERE id = NEW.attribute_definition_revision_id AND status = 'DRAFT') THEN
            RAISE EXCEPTION 'Catalog review target must be a draft revision';
        END IF;
        IF NEW.attribute_choice_revision_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM catalog_attributechoicerevision WHERE id = NEW.attribute_choice_revision_id AND status = 'DRAFT') THEN
            RAISE EXCEPTION 'Catalog review target must be a draft revision';
        END IF;
        IF NEW.brand_revision_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM catalog_brandrevision WHERE id = NEW.brand_revision_id AND status = 'DRAFT') THEN
            RAISE EXCEPTION 'Catalog review target must be a draft revision';
        END IF;
        IF NEW.variant_package_revision_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM catalog_variantpackagerevision WHERE id = NEW.variant_package_revision_id AND status = 'DRAFT') THEN
            RAISE EXCEPTION 'Catalog review target must be a draft revision';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.submitter_id IS DISTINCT FROM OLD.submitter_id
       OR NEW.action IS DISTINCT FROM OLD.action
       OR NEW.reason IS DISTINCT FROM OLD.reason
       OR NEW.required_approvals IS DISTINCT FROM OLD.required_approvals
       OR NEW.submitted_at IS DISTINCT FROM OLD.submitted_at
       OR NEW.category_revision_id IS DISTINCT FROM OLD.category_revision_id
       OR NEW.product_revision_id IS DISTINCT FROM OLD.product_revision_id
       OR NEW.product_model_revision_id IS DISTINCT FROM OLD.product_model_revision_id
       OR NEW.product_variant_revision_id IS DISTINCT FROM OLD.product_variant_revision_id
       OR NEW.attribute_definition_revision_id IS DISTINCT FROM OLD.attribute_definition_revision_id
       OR NEW.attribute_choice_revision_id IS DISTINCT FROM OLD.attribute_choice_revision_id
       OR NEW.brand_revision_id IS DISTINCT FROM OLD.brand_revision_id
       OR NEW.variant_package_revision_id IS DISTINCT FROM OLD.variant_package_revision_id
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'Catalog review request identity is immutable';
    END IF;
    IF OLD.status = 'SUBMITTED' AND NEW.status IN ('IN_REVIEW', 'WITHDRAWN') THEN
        IF NEW.status = 'WITHDRAWN' AND NEW.decided_at IS NULL THEN
            RAISE EXCEPTION 'Withdrawn request requires decided_at';
        END IF;
        RETURN NEW;
    ELSIF OLD.status = 'IN_REVIEW' AND NEW.status IN ('APPROVED', 'REJECTED', 'WITHDRAWN') THEN
        IF NEW.decided_at IS NULL THEN
            RAISE EXCEPTION 'Resolved request requires decided_at';
        END IF;
        SELECT COUNT(*) INTO approval_total FROM catalog_catalogreviewdecision
         WHERE request_id = OLD.id AND decision = 'APPROVE';
        SELECT EXISTS(SELECT 1 FROM catalog_catalogreviewdecision
         WHERE request_id = OLD.id AND decision = 'REJECT') INTO has_rejection;
        IF NEW.status = 'APPROVED' AND approval_total < OLD.required_approvals THEN
            RAISE EXCEPTION 'Insufficient independent approvals';
        END IF;
        IF NEW.status = 'REJECTED' AND NOT has_rejection THEN
            RAISE EXCEPTION 'Rejected request requires a rejection decision';
        END IF;
        RETURN NEW;
    ELSIF OLD.status = 'APPROVED' AND NEW.status = 'PUBLISHED' THEN
        IF NEW.published_at IS NULL OR NEW.decided_at IS DISTINCT FROM OLD.decided_at THEN
            RAISE EXCEPTION 'Published request requires published_at and preserves decided_at';
        END IF;
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'Invalid Catalog review request state transition: % -> %', OLD.status, NEW.status;
END;
$$;
CREATE TRIGGER catalog_review_request_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_catalogreviewrequest
FOR EACH ROW EXECUTE FUNCTION catalog_review_request_guard_fn();

CREATE OR REPLACE FUNCTION catalog_review_decision_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    request_status varchar(12);
    v_submitter_id bigint;
    v_creator_id bigint;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'Catalog review decisions are append-only';
    END IF;
    SELECT r.status, r.submitter_id INTO request_status, v_submitter_id
      FROM catalog_catalogreviewrequest r WHERE r.id = NEW.request_id FOR UPDATE;
    IF request_status IS DISTINCT FROM 'IN_REVIEW' THEN
        RAISE EXCEPTION 'Review decisions require an IN_REVIEW request';
    END IF;
    IF NEW.reviewer_id = v_submitter_id THEN
        RAISE EXCEPTION 'Submitter cannot review or approve own request';
    END IF;
    SELECT COALESCE(
        (SELECT cr.created_by_id FROM catalog_catalogreviewrequest rq JOIN catalog_categoryrevision cr ON cr.id = rq.category_revision_id WHERE rq.id = NEW.request_id),
        (SELECT pr.created_by_id FROM catalog_catalogreviewrequest rq JOIN catalog_productrevision pr ON pr.id = rq.product_revision_id WHERE rq.id = NEW.request_id),
        (SELECT mr.created_by_id FROM catalog_catalogreviewrequest rq JOIN catalog_productmodelrevision mr ON mr.id = rq.product_model_revision_id WHERE rq.id = NEW.request_id),
        (SELECT vr.created_by_id FROM catalog_catalogreviewrequest rq JOIN catalog_productvariantrevision vr ON vr.id = rq.product_variant_revision_id WHERE rq.id = NEW.request_id),
        (SELECT ar.created_by_id FROM catalog_catalogreviewrequest rq JOIN catalog_attributedefinitionrevision ar ON ar.id = rq.attribute_definition_revision_id WHERE rq.id = NEW.request_id),
        (SELECT acr.created_by_id FROM catalog_catalogreviewrequest rq JOIN catalog_attributechoicerevision acr ON acr.id = rq.attribute_choice_revision_id WHERE rq.id = NEW.request_id),
        (SELECT br.created_by_id FROM catalog_catalogreviewrequest rq JOIN catalog_brandrevision br ON br.id = rq.brand_revision_id WHERE rq.id = NEW.request_id),
        (SELECT vpr.created_by_id FROM catalog_catalogreviewrequest rq JOIN catalog_variantpackagerevision vpr ON vpr.id = rq.variant_package_revision_id WHERE rq.id = NEW.request_id)
    ) INTO v_creator_id;
    IF NEW.reviewer_id = v_creator_id THEN
        RAISE EXCEPTION 'Revision creator cannot review or approve own change';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER catalog_review_decision_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_catalogreviewdecision
FOR EACH ROW EXECUTE FUNCTION catalog_review_decision_guard_fn();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0028_product_relationship_publication_metadata_guard"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="product",
            name="lifecycle_status",
            field=models.CharField(
                choices=[("ACTIVE", "فعال"), ("RETIRED", "بازنشسته")],
                default="ACTIVE",
                max_length=8,
            ),
        ),
        migrations.AddField(
            model_name="product",
            name="lifecycle_changed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="product",
            name="lifecycle_changed_by",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="productmodel",
            name="lifecycle_status",
            field=models.CharField(
                choices=[("ACTIVE", "فعال"), ("RETIRED", "بازنشسته")],
                default="ACTIVE",
                max_length=8,
            ),
        ),
        migrations.AddField(
            model_name="productmodel",
            name="lifecycle_changed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="productmodel",
            name="lifecycle_changed_by",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="productvariant",
            name="lifecycle_status",
            field=models.CharField(
                choices=[("ACTIVE", "فعال"), ("RETIRED", "بازنشسته")],
                default="ACTIVE",
                max_length=8,
            ),
        ),
        migrations.AddField(
            model_name="productvariant",
            name="lifecycle_changed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="productvariant",
            name="lifecycle_changed_by",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="catalogreviewrequest",
            name="product_identity",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name="lifecycle_review_requests", to="catalog.product",
            ),
        ),
        migrations.AddField(
            model_name="catalogreviewrequest",
            name="product_model_identity",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name="lifecycle_review_requests", to="catalog.productmodel",
            ),
        ),
        migrations.AddField(
            model_name="catalogreviewrequest",
            name="product_variant_identity",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                related_name="lifecycle_review_requests", to="catalog.productvariant",
            ),
        ),
        migrations.AlterField(
            model_name="catalogreviewrequest",
            name="status",
            field=models.CharField(
                choices=[
                    ("SUBMITTED", "ارسال‌شده"), ("IN_REVIEW", "در حال بررسی"),
                    ("APPROVED", "تأییدشده"), ("REJECTED", "ردشده"),
                    ("WITHDRAWN", "پس‌گرفته‌شده"), ("PUBLISHED", "منتشرشده"),
                    ("APPLIED", "اجراشده"),
                ],
                default="SUBMITTED",
                max_length=12,
            ),
        ),
        migrations.RunPython(
            reject_legacy_revision_lifecycle_requests,
            refuse_reverse_with_lifecycle_requests,
        ),
        migrations.RemoveConstraint(
            model_name="catalogreviewrequest",
            name="catalog_review_exactly_one_revision",
        ),
        migrations.RemoveConstraint(
            model_name="catalogreviewrequest",
            name="catalog_review_timestamps_consistent",
        ),
        migrations.AddConstraint(
            model_name="product",
            constraint=models.CheckConstraint(
                condition=Q(lifecycle_status__in=["ACTIVE", "RETIRED"]),
                name="product_lifecycle_status_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="product",
            constraint=models.CheckConstraint(
                condition=Q(lifecycle_status="ACTIVE") | Q(lifecycle_changed_at__isnull=False),
                name="product_retired_requires_timestamp",
            ),
        ),
        migrations.AddConstraint(
            model_name="productmodel",
            constraint=models.CheckConstraint(
                condition=Q(lifecycle_status__in=["ACTIVE", "RETIRED"]),
                name="productmodel_lifecycle_status_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="productmodel",
            constraint=models.CheckConstraint(
                condition=Q(lifecycle_status="ACTIVE") | Q(lifecycle_changed_at__isnull=False),
                name="productmodel_retired_requires_timestamp",
            ),
        ),
        migrations.AddConstraint(
            model_name="productvariant",
            constraint=models.CheckConstraint(
                condition=Q(lifecycle_status__in=["ACTIVE", "RETIRED"]),
                name="productvariant_lifecycle_status_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="productvariant",
            constraint=models.CheckConstraint(
                condition=Q(lifecycle_status="ACTIVE") | Q(lifecycle_changed_at__isnull=False),
                name="productvariant_retired_requires_timestamp",
            ),
        ),
        migrations.AddConstraint(
            model_name="catalogreviewrequest",
            constraint=models.CheckConstraint(
                condition=(
                                        Q(category_revision__isnull=False, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True, product_identity__isnull=True, product_model_identity__isnull=True, product_variant_identity__isnull=True)
                    |                     Q(category_revision__isnull=True, product_revision__isnull=False, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True, product_identity__isnull=True, product_model_identity__isnull=True, product_variant_identity__isnull=True)
                    |                     Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=False, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True, product_identity__isnull=True, product_model_identity__isnull=True, product_variant_identity__isnull=True)
                    |                     Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=False, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True, product_identity__isnull=True, product_model_identity__isnull=True, product_variant_identity__isnull=True)
                    |                     Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=False, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True, product_identity__isnull=True, product_model_identity__isnull=True, product_variant_identity__isnull=True)
                    |                     Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=False, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True, product_identity__isnull=True, product_model_identity__isnull=True, product_variant_identity__isnull=True)
                    |                     Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=False, variant_package_revision__isnull=True, product_relationship_revision__isnull=True, product_identity__isnull=True, product_model_identity__isnull=True, product_variant_identity__isnull=True)
                    |                     Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=False, product_relationship_revision__isnull=True, product_identity__isnull=True, product_model_identity__isnull=True, product_variant_identity__isnull=True)
                    |                     Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=False, product_identity__isnull=True, product_model_identity__isnull=True, product_variant_identity__isnull=True)
                    |                     Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True, product_identity__isnull=False, product_model_identity__isnull=True, product_variant_identity__isnull=True)
                    |                     Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True, product_identity__isnull=True, product_model_identity__isnull=False, product_variant_identity__isnull=True)
                    |                     Q(category_revision__isnull=True, product_revision__isnull=True, product_model_revision__isnull=True, product_variant_revision__isnull=True, attribute_definition_revision__isnull=True, attribute_choice_revision__isnull=True, brand_revision__isnull=True, variant_package_revision__isnull=True, product_relationship_revision__isnull=True, product_identity__isnull=True, product_model_identity__isnull=True, product_variant_identity__isnull=False)
                ),
                name="catalog_review_exactly_one_target",
            ),
        ),
        migrations.AddConstraint(
            model_name="catalogreviewrequest",
            constraint=models.CheckConstraint(
                condition=(
                    Q(action__in=["PUBLISH", "MERGE"], product_identity__isnull=True,
                      product_model_identity__isnull=True, product_variant_identity__isnull=True)
                    | Q(action__in=["RETIRE", "RECOVER"], category_revision__isnull=True,
                        product_revision__isnull=True, product_model_revision__isnull=True,
                        product_variant_revision__isnull=True, attribute_definition_revision__isnull=True,
                        attribute_choice_revision__isnull=True, brand_revision__isnull=True,
                        variant_package_revision__isnull=True, product_relationship_revision__isnull=True)
                ),
                name="catalog_review_action_target_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="catalogreviewrequest",
            constraint=models.UniqueConstraint(
                fields=("product_identity",),
                condition=Q(product_identity__isnull=False, status__in=["SUBMITTED", "IN_REVIEW", "APPROVED"]),
                name="catalog_review_active_product_lifecycle_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="catalogreviewrequest",
            constraint=models.UniqueConstraint(
                fields=("product_model_identity",),
                condition=Q(product_model_identity__isnull=False, status__in=["SUBMITTED", "IN_REVIEW", "APPROVED"]),
                name="catalog_review_active_model_lifecycle_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="catalogreviewrequest",
            constraint=models.UniqueConstraint(
                fields=("product_variant_identity",),
                condition=Q(product_variant_identity__isnull=False, status__in=["SUBMITTED", "IN_REVIEW", "APPROVED"]),
                name="catalog_review_active_variant_lifecycle_uniq",
            ),
        ),
        migrations.AddConstraint(
            model_name="catalogreviewrequest",
            constraint=models.CheckConstraint(
                condition=(
                    Q(status__in=["SUBMITTED", "IN_REVIEW"], decided_at__isnull=True, published_at__isnull=True)
                    | Q(status__in=["APPROVED", "REJECTED", "WITHDRAWN", "APPLIED"],
                        decided_at__isnull=False, published_at__isnull=True)
                    | Q(status="PUBLISHED", decided_at__isnull=False, published_at__isnull=False)
                ),
                name="catalog_review_timestamps_consistent",
            ),
        ),
        migrations.RunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
