from django.db import migrations


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_revision_publication_context_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    v_review_target_column text;
    v_group_context text;
    v_authorized boolean;
    v_has_review_request boolean;
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status = 'PUBLISHED' THEN
            RAISE EXCEPTION 'Published catalog revisions cannot be deleted';
        END IF;
        RETURN OLD;
    END IF;

    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'DRAFT'
           OR NEW.published_at IS NOT NULL
           OR NEW.published_by_id IS NOT NULL THEN
            RAISE EXCEPTION 'Catalog revisions must be inserted as unpublished DRAFT rows';
        END IF;
        RETURN NEW;
    END IF;

    IF OLD.status = 'PUBLISHED' THEN
        RAISE EXCEPTION 'Published catalog revisions are immutable';
    END IF;

    v_review_target_column := CASE TG_TABLE_NAME
        WHEN 'catalog_categoryrevision' THEN 'category_revision_id'
        WHEN 'catalog_productrevision' THEN 'product_revision_id'
        WHEN 'catalog_productmodelrevision' THEN 'product_model_revision_id'
        WHEN 'catalog_productvariantrevision' THEN 'product_variant_revision_id'
        WHEN 'catalog_attributedefinitionrevision' THEN 'attribute_definition_revision_id'
        WHEN 'catalog_attributechoicerevision' THEN 'attribute_choice_revision_id'
        WHEN 'catalog_brandrevision' THEN 'brand_revision_id'
        WHEN 'catalog_variantpackagerevision' THEN 'variant_package_revision_id'
        ELSE NULL
    END;

    IF v_review_target_column IS NULL THEN
        RAISE EXCEPTION 'Unregistered catalog revision table: %', TG_TABLE_NAME;
    END IF;

    EXECUTE format(
        'SELECT EXISTS (SELECT 1 FROM catalog_catalogreviewrequest WHERE %I = $1)',
        v_review_target_column
    )
    INTO v_has_review_request
    USING OLD.id;

    IF COALESCE(v_has_review_request, false)
       AND (to_jsonb(NEW) - 'status' - 'published_at' - 'published_by_id')
           IS DISTINCT FROM
           (to_jsonb(OLD) - 'status' - 'published_at' - 'published_by_id') THEN
        RAISE EXCEPTION 'Catalog revision content is immutable after review submission';
    END IF;

    IF NEW.status NOT IN ('DRAFT', 'PUBLISHED') THEN
        RAISE EXCEPTION 'Invalid catalog revision status';
    END IF;

    IF NEW.status = 'DRAFT' THEN
        IF NEW.published_at IS NOT NULL OR NEW.published_by_id IS NOT NULL THEN
            RAISE EXCEPTION 'DRAFT catalog revisions cannot carry publication metadata';
        END IF;
        RETURN NEW;
    END IF;

    IF NEW.published_at IS NULL OR NEW.published_by_id IS NULL THEN
        RAISE EXCEPTION 'Published catalog revisions require publication metadata';
    END IF;

    v_group_context := current_setting('pinmarket.catalog_publication_group_id', true);
    EXECUTE format(
        'SELECT EXISTS (
            SELECT 1
              FROM catalog_catalogreviewrequest rq
              JOIN catalog_catalogpublicationgroupmember gm ON gm.review_request_id = rq.id
              JOIN catalog_catalogpublicationgroup grp ON grp.id = gm.group_id
             WHERE rq.%I = $1
               AND rq.status = ''APPROVED''
               AND rq.action = ''PUBLISH''
               AND grp.status = ''DRAFT''
               AND grp.id::text = $2
        )',
        v_review_target_column
    )
    INTO v_authorized
    USING NEW.id, v_group_context;

    IF NOT COALESCE(v_authorized, false) THEN
        RAISE EXCEPTION 'Catalog revision publication requires its exact approved PublicationGroup context';
    END IF;

    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION catalog_identity_current_revision_context_guard_fn()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    v_revision_table text;
    v_revision_owner_column text;
    v_review_target_column text;
    v_revision_status varchar(12);
    v_revision_owner_id bigint;
    v_group_context text;
    v_authorized boolean;
BEGIN
    IF TG_OP = 'UPDATE'
       AND NEW.current_published_revision_id IS NOT DISTINCT FROM OLD.current_published_revision_id THEN
        RETURN NEW;
    END IF;

    IF NEW.current_published_revision_id IS NULL THEN
        IF TG_OP = 'UPDATE' AND OLD.current_published_revision_id IS NOT NULL THEN
            RAISE EXCEPTION 'A published catalog identity pointer cannot be cleared';
        END IF;
        RETURN NEW;
    END IF;

    CASE TG_TABLE_NAME
        WHEN 'catalog_category' THEN
            v_revision_table := 'catalog_categoryrevision';
            v_revision_owner_column := 'category_id';
            v_review_target_column := 'category_revision_id';
        WHEN 'catalog_product' THEN
            v_revision_table := 'catalog_productrevision';
            v_revision_owner_column := 'product_id';
            v_review_target_column := 'product_revision_id';
        WHEN 'catalog_productmodel' THEN
            v_revision_table := 'catalog_productmodelrevision';
            v_revision_owner_column := 'product_model_id';
            v_review_target_column := 'product_model_revision_id';
        WHEN 'catalog_productvariant' THEN
            v_revision_table := 'catalog_productvariantrevision';
            v_revision_owner_column := 'product_variant_id';
            v_review_target_column := 'product_variant_revision_id';
        WHEN 'catalog_attributedefinition' THEN
            v_revision_table := 'catalog_attributedefinitionrevision';
            v_revision_owner_column := 'attribute_definition_id';
            v_review_target_column := 'attribute_definition_revision_id';
        WHEN 'catalog_attributechoice' THEN
            v_revision_table := 'catalog_attributechoicerevision';
            v_revision_owner_column := 'attribute_choice_id';
            v_review_target_column := 'attribute_choice_revision_id';
        WHEN 'catalog_brand' THEN
            v_revision_table := 'catalog_brandrevision';
            v_revision_owner_column := 'brand_id';
            v_review_target_column := 'brand_revision_id';
        WHEN 'catalog_variantpackage' THEN
            v_revision_table := 'catalog_variantpackagerevision';
            v_revision_owner_column := 'variant_package_id';
            v_review_target_column := 'variant_package_revision_id';
        ELSE
            RAISE EXCEPTION 'Unregistered catalog identity table: %', TG_TABLE_NAME;
    END CASE;

    EXECUTE format(
        'SELECT status, %I FROM %I WHERE id = $1',
        v_revision_owner_column,
        v_revision_table
    )
    INTO v_revision_status, v_revision_owner_id
    USING NEW.current_published_revision_id;

    IF v_revision_status IS NULL
       OR v_revision_status <> 'PUBLISHED'
       OR v_revision_owner_id IS DISTINCT FROM NEW.id THEN
        RAISE EXCEPTION 'Current catalog revision must be published and belong to this identity';
    END IF;

    v_group_context := current_setting('pinmarket.catalog_publication_group_id', true);
    EXECUTE format(
        'SELECT EXISTS (
            SELECT 1
              FROM catalog_catalogreviewrequest rq
              JOIN catalog_catalogpublicationgroupmember gm ON gm.review_request_id = rq.id
              JOIN catalog_catalogpublicationgroup grp ON grp.id = gm.group_id
             WHERE rq.%I = $1
               AND rq.status = ''APPROVED''
               AND rq.action = ''PUBLISH''
               AND grp.status = ''DRAFT''
               AND grp.id::text = $2
        )',
        v_review_target_column
    )
    INTO v_authorized
    USING NEW.current_published_revision_id, v_group_context;

    IF NOT COALESCE(v_authorized, false) THEN
        RAISE EXCEPTION 'Catalog identity pointer changes require the exact approved PublicationGroup context';
    END IF;

    RETURN NEW;
END;
$$;

-- Revision families governed here. ProductRelationshipRevision has its own
-- stronger endpoint/cycle/publication guard from migration 0024.
CREATE TRIGGER catalog_categoryrevision_publication_context_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_categoryrevision
FOR EACH ROW EXECUTE FUNCTION catalog_revision_publication_context_guard_fn();

CREATE TRIGGER catalog_productrevision_publication_context_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_productrevision
FOR EACH ROW EXECUTE FUNCTION catalog_revision_publication_context_guard_fn();

CREATE TRIGGER catalog_productmodelrevision_publication_context_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_productmodelrevision
FOR EACH ROW EXECUTE FUNCTION catalog_revision_publication_context_guard_fn();

CREATE TRIGGER catalog_productvariantrevision_publication_context_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_productvariantrevision
FOR EACH ROW EXECUTE FUNCTION catalog_revision_publication_context_guard_fn();

CREATE TRIGGER catalog_attributedefinitionrevision_publication_context_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_attributedefinitionrevision
FOR EACH ROW EXECUTE FUNCTION catalog_revision_publication_context_guard_fn();

CREATE TRIGGER catalog_attributechoicerevision_publication_context_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_attributechoicerevision
FOR EACH ROW EXECUTE FUNCTION catalog_revision_publication_context_guard_fn();

CREATE TRIGGER catalog_brandrevision_publication_context_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_brandrevision
FOR EACH ROW EXECUTE FUNCTION catalog_revision_publication_context_guard_fn();

CREATE TRIGGER catalog_variantpackagerevision_publication_context_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_variantpackagerevision
FOR EACH ROW EXECUTE FUNCTION catalog_revision_publication_context_guard_fn();

CREATE TRIGGER catalog_category_current_revision_context_guard
BEFORE INSERT OR UPDATE OF current_published_revision_id ON catalog_category
FOR EACH ROW EXECUTE FUNCTION catalog_identity_current_revision_context_guard_fn();

CREATE TRIGGER catalog_product_current_revision_context_guard
BEFORE INSERT OR UPDATE OF current_published_revision_id ON catalog_product
FOR EACH ROW EXECUTE FUNCTION catalog_identity_current_revision_context_guard_fn();

CREATE TRIGGER catalog_productmodel_current_revision_context_guard
BEFORE INSERT OR UPDATE OF current_published_revision_id ON catalog_productmodel
FOR EACH ROW EXECUTE FUNCTION catalog_identity_current_revision_context_guard_fn();

CREATE TRIGGER catalog_productvariant_current_revision_context_guard
BEFORE INSERT OR UPDATE OF current_published_revision_id ON catalog_productvariant
FOR EACH ROW EXECUTE FUNCTION catalog_identity_current_revision_context_guard_fn();

CREATE TRIGGER catalog_attributedefinition_current_revision_context_guard
BEFORE INSERT OR UPDATE OF current_published_revision_id ON catalog_attributedefinition
FOR EACH ROW EXECUTE FUNCTION catalog_identity_current_revision_context_guard_fn();

CREATE TRIGGER catalog_attributechoice_current_revision_context_guard
BEFORE INSERT OR UPDATE OF current_published_revision_id ON catalog_attributechoice
FOR EACH ROW EXECUTE FUNCTION catalog_identity_current_revision_context_guard_fn();

CREATE TRIGGER catalog_brand_current_revision_context_guard
BEFORE INSERT OR UPDATE OF current_published_revision_id ON catalog_brand
FOR EACH ROW EXECUTE FUNCTION catalog_identity_current_revision_context_guard_fn();

CREATE TRIGGER catalog_variantpackage_current_revision_context_guard
BEFORE INSERT OR UPDATE OF current_published_revision_id ON catalog_variantpackage
FOR EACH ROW EXECUTE FUNCTION catalog_identity_current_revision_context_guard_fn();
"""

REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS catalog_variantpackage_current_revision_context_guard ON catalog_variantpackage;
DROP TRIGGER IF EXISTS catalog_brand_current_revision_context_guard ON catalog_brand;
DROP TRIGGER IF EXISTS catalog_attributechoice_current_revision_context_guard ON catalog_attributechoice;
DROP TRIGGER IF EXISTS catalog_attributedefinition_current_revision_context_guard ON catalog_attributedefinition;
DROP TRIGGER IF EXISTS catalog_productvariant_current_revision_context_guard ON catalog_productvariant;
DROP TRIGGER IF EXISTS catalog_productmodel_current_revision_context_guard ON catalog_productmodel;
DROP TRIGGER IF EXISTS catalog_product_current_revision_context_guard ON catalog_product;
DROP TRIGGER IF EXISTS catalog_category_current_revision_context_guard ON catalog_category;

DROP TRIGGER IF EXISTS catalog_variantpackagerevision_publication_context_guard ON catalog_variantpackagerevision;
DROP TRIGGER IF EXISTS catalog_brandrevision_publication_context_guard ON catalog_brandrevision;
DROP TRIGGER IF EXISTS catalog_attributechoicerevision_publication_context_guard ON catalog_attributechoicerevision;
DROP TRIGGER IF EXISTS catalog_attributedefinitionrevision_publication_context_guard ON catalog_attributedefinitionrevision;
DROP TRIGGER IF EXISTS catalog_productvariantrevision_publication_context_guard ON catalog_productvariantrevision;
DROP TRIGGER IF EXISTS catalog_productmodelrevision_publication_context_guard ON catalog_productmodelrevision;
DROP TRIGGER IF EXISTS catalog_productrevision_publication_context_guard ON catalog_productrevision;
DROP TRIGGER IF EXISTS catalog_categoryrevision_publication_context_guard ON catalog_categoryrevision;

DROP FUNCTION IF EXISTS catalog_identity_current_revision_context_guard_fn();
DROP FUNCTION IF EXISTS catalog_revision_publication_context_guard_fn();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0026_brand_alias_normalization_guard"),
    ]

    operations = [
        migrations.RunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
