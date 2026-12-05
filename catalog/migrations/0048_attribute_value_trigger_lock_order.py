from django.db import migrations

FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_attribute_value_integrity_guard_fn()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    owner_status varchar(12);
    category_revision_id bigint;
    product_revision_id bigint;
    discovered_product_revision_id bigint;
    expected_scope varchar(12);
    definition_scope varchar(12);
    data_type varchar(20);
    definition_status varchar(12);
    text_min integer;
    text_max integer;
    integer_min bigint;
    integer_max bigint;
    decimal_min numeric(18,6);
    decimal_max numeric(18,6);
    date_min date;
    date_max date;
    config_id bigint;
    pinned_definition_revision_id bigint;
    config_enabled boolean;
    owner_revision_id bigint;
BEGIN
    -- Direct DML must use the same parent-to-child revision order as the
    -- application service and publication: CategoryRevision -> ProductRevision
    -- -> dependent Model/Variant revision. Discover IDs without retaining locks,
    -- then re-read and validate every relationship after acquiring the locks.
    IF TG_TABLE_NAME = 'catalog_productattributevalue' THEN
        expected_scope := 'PRODUCT';
        owner_revision_id := CASE WHEN TG_OP = 'DELETE' THEN OLD.product_revision_id ELSE NEW.product_revision_id END;
        SELECT pr.category_revision_id INTO category_revision_id
          FROM catalog_productrevision pr WHERE pr.id = owner_revision_id;
        product_revision_id := owner_revision_id;
    ELSIF TG_TABLE_NAME = 'catalog_productmodelattributevalue' THEN
        expected_scope := 'MODEL';
        owner_revision_id := CASE WHEN TG_OP = 'DELETE' THEN OLD.product_model_revision_id ELSE NEW.product_model_revision_id END;
        SELECT mr.product_revision_id INTO product_revision_id
          FROM catalog_productmodelrevision mr WHERE mr.id = owner_revision_id;
        SELECT pr.category_revision_id INTO category_revision_id
          FROM catalog_productrevision pr WHERE pr.id = product_revision_id;
    ELSE
        expected_scope := 'VARIANT';
        owner_revision_id := CASE WHEN TG_OP = 'DELETE' THEN OLD.product_variant_revision_id ELSE NEW.product_variant_revision_id END;
        SELECT vr.product_revision_id INTO product_revision_id
          FROM catalog_productvariantrevision vr WHERE vr.id = owner_revision_id;
        SELECT pr.category_revision_id INTO category_revision_id
          FROM catalog_productrevision pr WHERE pr.id = product_revision_id;
    END IF;

    IF category_revision_id IS NULL OR product_revision_id IS NULL THEN
        RAISE EXCEPTION 'Attribute value owner revision chain does not exist';
    END IF;

    PERFORM 1 FROM catalog_categoryrevision
     WHERE id = category_revision_id
     FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Attribute value owner has no valid CategoryRevision';
    END IF;

    SELECT pr.category_revision_id INTO discovered_product_revision_id
      FROM catalog_productrevision pr
     WHERE pr.id = product_revision_id
     FOR UPDATE;
    IF NOT FOUND OR discovered_product_revision_id IS DISTINCT FROM category_revision_id THEN
        RAISE EXCEPTION 'Attribute value ProductRevision category pin changed during lock acquisition';
    END IF;

    IF TG_TABLE_NAME = 'catalog_productattributevalue' THEN
        owner_status := (SELECT status FROM catalog_productrevision WHERE id = owner_revision_id);
    ELSIF TG_TABLE_NAME = 'catalog_productmodelattributevalue' THEN
        SELECT mr.status, mr.product_revision_id INTO owner_status, discovered_product_revision_id
          FROM catalog_productmodelrevision mr
         WHERE mr.id = owner_revision_id
         FOR UPDATE;
        IF NOT FOUND OR discovered_product_revision_id IS DISTINCT FROM product_revision_id THEN
            RAISE EXCEPTION 'Attribute value ModelRevision parent changed during lock acquisition';
        END IF;
    ELSE
        SELECT vr.status, vr.product_revision_id INTO owner_status, discovered_product_revision_id
          FROM catalog_productvariantrevision vr
         WHERE vr.id = owner_revision_id
         FOR UPDATE;
        IF NOT FOUND OR discovered_product_revision_id IS DISTINCT FROM product_revision_id THEN
            RAISE EXCEPTION 'Attribute value VariantRevision parent changed during lock acquisition';
        END IF;
    END IF;

    IF owner_status IS DISTINCT FROM 'DRAFT' THEN
        RAISE EXCEPTION 'Attribute values can only be changed on draft owner revisions';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;

    IF TG_TABLE_NAME = 'catalog_productattributevalue' THEN
        IF TG_OP = 'UPDATE' AND (
            NEW.product_revision_id IS DISTINCT FROM OLD.product_revision_id
            OR NEW.attribute_definition_revision_id IS DISTINCT FROM OLD.attribute_definition_revision_id
        ) THEN
            RAISE EXCEPTION 'Attribute value owner and definition revision are immutable';
        END IF;
    ELSIF TG_TABLE_NAME = 'catalog_productmodelattributevalue' THEN
        IF TG_OP = 'UPDATE' AND (
            NEW.product_model_revision_id IS DISTINCT FROM OLD.product_model_revision_id
            OR NEW.attribute_definition_revision_id IS DISTINCT FROM OLD.attribute_definition_revision_id
        ) THEN
            RAISE EXCEPTION 'Attribute value owner and definition revision are immutable';
        END IF;
    ELSE
        IF TG_OP = 'UPDATE' AND (
            NEW.product_variant_revision_id IS DISTINCT FROM OLD.product_variant_revision_id
            OR NEW.attribute_definition_revision_id IS DISTINCT FROM OLD.attribute_definition_revision_id
        ) THEN
            RAISE EXCEPTION 'Attribute value owner and definition revision are immutable';
        END IF;
    END IF;

    SELECT d.scope, d.data_type, r.status,
           r.text_min_length, r.text_max_length,
           r.integer_min, r.integer_max,
           r.decimal_min, r.decimal_max,
           r.date_min, r.date_max
      INTO definition_scope, data_type, definition_status,
           text_min, text_max, integer_min, integer_max,
           decimal_min, decimal_max, date_min, date_max
      FROM catalog_attributedefinitionrevision r
      JOIN catalog_attributedefinition d ON d.id = r.attribute_definition_id
     WHERE r.id = NEW.attribute_definition_revision_id;

    IF definition_status IS DISTINCT FROM 'PUBLISHED'
       OR definition_scope IS DISTINCT FROM expected_scope THEN
        RAISE EXCEPTION 'Attribute definition revision is unpublished or has the wrong scope';
    END IF;

    SELECT effective.category_attribute_id,
           effective.attribute_definition_revision_id,
           effective.is_enabled
      INTO config_id, pinned_definition_revision_id, config_enabled
      FROM catalog_effective_category_attribute(
          category_revision_id,
          (SELECT attribute_definition_id
             FROM catalog_attributedefinitionrevision
            WHERE id = NEW.attribute_definition_revision_id)
      ) effective;

    IF config_id IS NULL OR config_enabled IS DISTINCT FROM true
       OR pinned_definition_revision_id IS DISTINCT FROM NEW.attribute_definition_revision_id THEN
        RAISE EXCEPTION 'Attribute is not enabled and pinned to this exact definition revision in the effective category configuration';
    END IF;

    IF data_type = 'TEXT' THEN
        IF text_min IS NOT NULL AND char_length(NEW.text_value) < text_min THEN
            RAISE EXCEPTION 'Text attribute value is shorter than its configured minimum';
        END IF;
        IF text_max IS NOT NULL AND char_length(NEW.text_value) > text_max THEN
            RAISE EXCEPTION 'Text attribute value exceeds its configured maximum';
        END IF;
    ELSIF data_type = 'INTEGER' THEN
        IF integer_min IS NOT NULL AND NEW.integer_value < integer_min THEN
            RAISE EXCEPTION 'Integer attribute value is below its configured minimum';
        END IF;
        IF integer_max IS NOT NULL AND NEW.integer_value > integer_max THEN
            RAISE EXCEPTION 'Integer attribute value exceeds its configured maximum';
        END IF;
    ELSIF data_type = 'DECIMAL' THEN
        IF decimal_min IS NOT NULL AND NEW.decimal_value < decimal_min THEN
            RAISE EXCEPTION 'Decimal attribute value is below its configured minimum';
        END IF;
        IF decimal_max IS NOT NULL AND NEW.decimal_value > decimal_max THEN
            RAISE EXCEPTION 'Decimal attribute value exceeds its configured maximum';
        END IF;
    ELSIF data_type = 'DATE' THEN
        IF date_min IS NOT NULL AND NEW.date_value < date_min THEN
            RAISE EXCEPTION 'Date attribute value is below its configured minimum';
        END IF;
        IF date_max IS NOT NULL AND NEW.date_value > date_max THEN
            RAISE EXCEPTION 'Date attribute value exceeds its configured maximum';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;
"""

class Migration(migrations.Migration):
    dependencies = [("catalog", "0047_saleunit_identity_guard")]
    operations = [migrations.RunSQL(FORWARD_SQL, migrations.RunSQL.noop)]
