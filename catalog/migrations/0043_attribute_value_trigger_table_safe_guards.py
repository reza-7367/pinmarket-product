from django.db import migrations


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_attribute_value_integrity_guard_fn()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    owner_status varchar(12);
    category_revision_id bigint;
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
BEGIN
    IF TG_TABLE_NAME = 'catalog_productattributevalue' THEN
        expected_scope := 'PRODUCT';
        IF TG_OP = 'DELETE' THEN
            SELECT status INTO owner_status
              FROM catalog_productrevision
             WHERE id = OLD.product_revision_id
             FOR UPDATE;
        ELSE
            IF TG_OP = 'UPDATE' THEN
                IF NEW.product_revision_id IS DISTINCT FROM OLD.product_revision_id
                   OR NEW.attribute_definition_revision_id IS DISTINCT FROM OLD.attribute_definition_revision_id THEN
                    RAISE EXCEPTION 'Attribute value owner and definition revision are immutable';
                END IF;
            END IF;
            SELECT pr.status, pr.category_revision_id
              INTO owner_status, category_revision_id
              FROM catalog_productrevision pr
             WHERE pr.id = NEW.product_revision_id
             FOR UPDATE OF pr;
        END IF;
    ELSIF TG_TABLE_NAME = 'catalog_productmodelattributevalue' THEN
        expected_scope := 'MODEL';
        IF TG_OP = 'DELETE' THEN
            SELECT mr.status INTO owner_status
              FROM catalog_productmodelrevision mr
             WHERE mr.id = OLD.product_model_revision_id
             FOR UPDATE;
        ELSE
            IF TG_OP = 'UPDATE' THEN
                IF NEW.product_model_revision_id IS DISTINCT FROM OLD.product_model_revision_id
                   OR NEW.attribute_definition_revision_id IS DISTINCT FROM OLD.attribute_definition_revision_id THEN
                    RAISE EXCEPTION 'Attribute value owner and definition revision are immutable';
                END IF;
            END IF;
            SELECT mr.status, pr.category_revision_id
              INTO owner_status, category_revision_id
              FROM catalog_productmodelrevision mr
              JOIN catalog_productrevision pr ON pr.id = mr.product_revision_id
             WHERE mr.id = NEW.product_model_revision_id
             FOR UPDATE OF mr, pr;
        END IF;
    ELSE
        expected_scope := 'VARIANT';
        IF TG_OP = 'DELETE' THEN
            SELECT vr.status INTO owner_status
              FROM catalog_productvariantrevision vr
             WHERE vr.id = OLD.product_variant_revision_id
             FOR UPDATE;
        ELSE
            IF TG_OP = 'UPDATE' THEN
                IF NEW.product_variant_revision_id IS DISTINCT FROM OLD.product_variant_revision_id
                   OR NEW.attribute_definition_revision_id IS DISTINCT FROM OLD.attribute_definition_revision_id THEN
                    RAISE EXCEPTION 'Attribute value owner and definition revision are immutable';
                END IF;
            END IF;
            SELECT vr.status, pr.category_revision_id
              INTO owner_status, category_revision_id
              FROM catalog_productvariantrevision vr
              JOIN catalog_productrevision pr ON pr.id = vr.product_revision_id
             WHERE vr.id = NEW.product_variant_revision_id
             FOR UPDATE OF vr, pr;
        END IF;
    END IF;

    IF owner_status IS DISTINCT FROM 'DRAFT' THEN
        RAISE EXCEPTION 'Attribute values can only be changed on draft owner revisions';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;

    PERFORM 1
      FROM catalog_categoryrevision cr
     WHERE cr.id = category_revision_id
     FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Attribute value owner has no valid CategoryRevision';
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
    dependencies = [("catalog", "0042_gtin_trigger_lock_order")]
    operations = [migrations.RunSQL(FORWARD_SQL, migrations.RunSQL.noop)]
