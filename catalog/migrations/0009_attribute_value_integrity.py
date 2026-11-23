from django.db import migrations


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_effective_category_attribute(
    p_category_revision_id bigint,
    p_attribute_definition_id bigint
)
RETURNS TABLE (
    category_attribute_id bigint,
    attribute_definition_revision_id bigint,
    is_enabled boolean,
    allowed_choice_mode varchar(12)
)
LANGUAGE sql
STABLE
AS $$
    WITH RECURSIVE category_chain(id, parent_revision_id, depth, path) AS (
        SELECT id, parent_revision_id, 0, ARRAY[id]
          FROM catalog_categoryrevision
         WHERE id = p_category_revision_id
        UNION ALL
        SELECT parent.id, parent.parent_revision_id, child.depth + 1, child.path || parent.id
          FROM catalog_categoryrevision parent
          JOIN category_chain child ON parent.id = child.parent_revision_id
         WHERE NOT parent.id = ANY(child.path)
    )
    SELECT ca.id, ca.attribute_definition_revision_id, ca.is_enabled, ca.allowed_choice_mode
      FROM category_chain chain
      JOIN catalog_categoryattribute ca
        ON ca.category_revision_id = chain.id
       AND ca.attribute_definition_id = p_attribute_definition_id
     ORDER BY chain.depth
     LIMIT 1;
$$;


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
            IF TG_OP = 'UPDATE' AND (
                NEW.product_revision_id IS DISTINCT FROM OLD.product_revision_id
                OR NEW.attribute_definition_revision_id IS DISTINCT FROM OLD.attribute_definition_revision_id
            ) THEN
                RAISE EXCEPTION 'Attribute value owner and definition revision are immutable';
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
            IF TG_OP = 'UPDATE' AND (
                NEW.product_model_revision_id IS DISTINCT FROM OLD.product_model_revision_id
                OR NEW.attribute_definition_revision_id IS DISTINCT FROM OLD.attribute_definition_revision_id
            ) THEN
                RAISE EXCEPTION 'Attribute value owner and definition revision are immutable';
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
            IF TG_OP = 'UPDATE' AND (
                NEW.product_variant_revision_id IS DISTINCT FROM OLD.product_variant_revision_id
                OR NEW.attribute_definition_revision_id IS DISTINCT FROM OLD.attribute_definition_revision_id
            ) THEN
                RAISE EXCEPTION 'Attribute value owner and definition revision are immutable';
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

CREATE TRIGGER catalog_product_attr_value_integrity_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_productattributevalue
FOR EACH ROW EXECUTE FUNCTION catalog_attribute_value_integrity_guard_fn();
CREATE TRIGGER catalog_model_attr_value_integrity_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_productmodelattributevalue
FOR EACH ROW EXECUTE FUNCTION catalog_attribute_value_integrity_guard_fn();
CREATE TRIGGER catalog_variant_attr_value_integrity_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_productvariantattributevalue
FOR EACH ROW EXECUTE FUNCTION catalog_attribute_value_integrity_guard_fn();


CREATE OR REPLACE FUNCTION catalog_attribute_value_choice_integrity_guard_fn()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    owner_status varchar(12);
    category_revision_id bigint;
    definition_revision_id bigint;
    definition_id bigint;
    config_id bigint;
    pinned_definition_revision_id bigint;
    config_enabled boolean;
    choice_mode varchar(12);
    selected_choice_definition_id bigint;
    selected_choice_status varchar(12);
    selected_choice_active boolean;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        RAISE EXCEPTION 'Attribute value selections are immutable; delete and recreate the selection';
    END IF;

    IF TG_OP = 'DELETE' THEN
        IF OLD.product_value_id IS NOT NULL THEN
            SELECT r.status INTO owner_status
              FROM catalog_productattributevalue v
              JOIN catalog_productrevision r ON r.id = v.product_revision_id
             WHERE v.id = OLD.product_value_id
             FOR UPDATE OF v, r;
        ELSIF OLD.product_model_value_id IS NOT NULL THEN
            SELECT r.status INTO owner_status
              FROM catalog_productmodelattributevalue v
              JOIN catalog_productmodelrevision r ON r.id = v.product_model_revision_id
             WHERE v.id = OLD.product_model_value_id
             FOR UPDATE OF v, r;
        ELSE
            SELECT r.status INTO owner_status
              FROM catalog_productvariantattributevalue v
              JOIN catalog_productvariantrevision r ON r.id = v.product_variant_revision_id
             WHERE v.id = OLD.product_variant_value_id
             FOR UPDATE OF v, r;
        END IF;
        IF owner_status IS DISTINCT FROM 'DRAFT' THEN
            RAISE EXCEPTION 'Published revision choices are immutable';
        END IF;
        RETURN OLD;
    END IF;

    IF (CASE WHEN NEW.product_value_id IS NULL THEN 0 ELSE 1 END)
       + (CASE WHEN NEW.product_model_value_id IS NULL THEN 0 ELSE 1 END)
       + (CASE WHEN NEW.product_variant_value_id IS NULL THEN 0 ELSE 1 END) <> 1 THEN
        RAISE EXCEPTION 'Exactly one attribute value owner is required';
    END IF;

    IF NEW.product_value_id IS NOT NULL THEN
        SELECT r.status, r.category_revision_id, v.attribute_definition_revision_id
          INTO owner_status, category_revision_id, definition_revision_id
          FROM catalog_productattributevalue v
          JOIN catalog_productrevision r ON r.id = v.product_revision_id
         WHERE v.id = NEW.product_value_id
         FOR UPDATE OF v, r;
    ELSIF NEW.product_model_value_id IS NOT NULL THEN
        SELECT mr.status, pr.category_revision_id, v.attribute_definition_revision_id
          INTO owner_status, category_revision_id, definition_revision_id
          FROM catalog_productmodelattributevalue v
          JOIN catalog_productmodelrevision mr ON mr.id = v.product_model_revision_id
          JOIN catalog_productrevision pr ON pr.id = mr.product_revision_id
         WHERE v.id = NEW.product_model_value_id
         FOR UPDATE OF v, mr, pr;
    ELSE
        SELECT vr.status, pr.category_revision_id, v.attribute_definition_revision_id
          INTO owner_status, category_revision_id, definition_revision_id
          FROM catalog_productvariantattributevalue v
          JOIN catalog_productvariantrevision vr ON vr.id = v.product_variant_revision_id
          JOIN catalog_productrevision pr ON pr.id = vr.product_revision_id
         WHERE v.id = NEW.product_variant_value_id
         FOR UPDATE OF v, vr, pr;
    END IF;

    IF owner_status IS DISTINCT FROM 'DRAFT' THEN
        RAISE EXCEPTION 'Choices can only be added to values owned by draft revisions';
    END IF;

    PERFORM 1
      FROM catalog_categoryrevision cr
     WHERE cr.id = category_revision_id
     FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Choice value owner has no valid CategoryRevision';
    END IF;

    SELECT attribute_definition_id INTO definition_id
      FROM catalog_attributedefinitionrevision
     WHERE id = definition_revision_id
       AND status = 'PUBLISHED';

    SELECT effective.category_attribute_id,
           effective.attribute_definition_revision_id,
           effective.is_enabled,
           effective.allowed_choice_mode
      INTO config_id, pinned_definition_revision_id, config_enabled, choice_mode
      FROM catalog_effective_category_attribute(
          category_revision_id, definition_id
      ) effective;

    IF config_id IS NULL OR config_enabled IS DISTINCT FROM true
       OR pinned_definition_revision_id IS DISTINCT FROM definition_revision_id THEN
        RAISE EXCEPTION 'Choice value is not enabled and pinned in the effective category configuration';
    END IF;

    SELECT c.attribute_definition_id, r.status, r.is_active
      INTO selected_choice_definition_id, selected_choice_status, selected_choice_active
      FROM catalog_attributechoicerevision r
      JOIN catalog_attributechoice c ON c.id = r.attribute_choice_id
     WHERE r.id = NEW.choice_revision_id;

    IF selected_choice_definition_id IS DISTINCT FROM definition_id
       OR selected_choice_status IS DISTINCT FROM 'PUBLISHED'
       OR selected_choice_active IS DISTINCT FROM true THEN
        RAISE EXCEPTION 'Selected choice must be active, published and owned by the same attribute definition';
    END IF;

    IF choice_mode = 'RESTRICTED'
       AND NOT EXISTS (
           SELECT 1
             FROM catalog_categoryattributechoice allowed
            WHERE allowed.category_attribute_id = config_id
              AND allowed.choice_revision_id = NEW.choice_revision_id
       ) THEN
        RAISE EXCEPTION 'Selected choice is outside the effective category allowed-choice set';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER catalog_attribute_value_choice_integrity_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_attributevaluechoice
FOR EACH ROW EXECUTE FUNCTION catalog_attribute_value_choice_integrity_guard_fn();


CREATE OR REPLACE FUNCTION catalog_category_attribute_integrity_guard_fn()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    parent_revision_id bigint;
    inherited_config_id bigint;
    inherited_required boolean;
    inherited_enabled boolean;
    inherited_choice_mode varchar(12);
    attribute_data_type varchar(20);
    category_status varchar(12);
BEGIN
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;

    IF NEW.is_required AND NOT NEW.is_enabled THEN
        RAISE EXCEPTION 'A required CategoryAttribute must be enabled';
    END IF;

    SELECT d.data_type INTO attribute_data_type
      FROM catalog_attributedefinition d
     WHERE d.id = NEW.attribute_definition_id;
    IF attribute_data_type NOT IN ('SINGLE_CHOICE', 'MULTIPLE_CHOICE')
       AND NEW.allowed_choice_mode <> 'ALL' THEN
        RAISE EXCEPTION 'Only choice attributes may restrict allowed choices';
    END IF;

    IF NEW.allowed_choice_mode = 'ALL'
       AND EXISTS (
           SELECT 1 FROM catalog_categoryattributechoice
            WHERE category_attribute_id = NEW.id
       ) THEN
        RAISE EXCEPTION 'ALL choice mode cannot retain explicit allowed-choice rows';
    END IF;

    SELECT cr.parent_revision_id, cr.status
      INTO parent_revision_id, category_status
      FROM catalog_categoryrevision cr
     WHERE cr.id = NEW.category_revision_id
     FOR UPDATE OF cr;

    IF category_status IS DISTINCT FROM 'DRAFT' THEN
        RAISE EXCEPTION 'CategoryAttribute can only change on a draft CategoryRevision';
    END IF;

    IF parent_revision_id IS NULL THEN
        RETURN NEW;
    END IF;

    SELECT effective.category_attribute_id,
           inherited.is_required,
           inherited.is_enabled,
           inherited.allowed_choice_mode
      INTO inherited_config_id, inherited_required, inherited_enabled, inherited_choice_mode
      FROM catalog_effective_category_attribute(
          parent_revision_id, NEW.attribute_definition_id
      ) effective
      JOIN catalog_categoryattribute inherited
        ON inherited.id = effective.category_attribute_id;

    IF inherited_config_id IS NOT NULL THEN
        IF COALESCE(inherited_required AND inherited_enabled, false)
           AND (NOT NEW.is_enabled OR NOT NEW.is_required) THEN
            RAISE EXCEPTION 'A child CategoryRevision cannot weaken or disable a required inherited attribute';
        END IF;
        IF inherited_choice_mode = 'RESTRICTED'
           AND NEW.allowed_choice_mode <> 'RESTRICTED' THEN
            RAISE EXCEPTION 'A child CategoryRevision cannot remove an inherited restricted-choice policy';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER catalog_category_attribute_integrity_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_categoryattribute
FOR EACH ROW EXECUTE FUNCTION catalog_category_attribute_integrity_guard_fn();


CREATE OR REPLACE FUNCTION catalog_category_attribute_choice_integrity_guard_fn()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    category_status varchar(12);
    category_parent_id bigint;
    definition_id bigint;
    choice_definition_id bigint;
    inherited_config_id bigint;
    inherited_choice_mode varchar(12);
    choice_identity_id bigint;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        RAISE EXCEPTION 'CategoryAttributeChoice rows are immutable; delete and recreate the row';
    END IF;

    IF TG_OP = 'DELETE' THEN
        SELECT cr.status INTO category_status
          FROM catalog_categoryattribute ca
          JOIN catalog_categoryrevision cr ON cr.id = ca.category_revision_id
         WHERE ca.id = OLD.category_attribute_id
         FOR UPDATE OF cr;
        IF category_status IS DISTINCT FROM 'DRAFT' THEN
            RAISE EXCEPTION 'Published CategoryRevision choice configuration is immutable';
        END IF;
        RETURN OLD;
    END IF;

    SELECT ca.attribute_definition_id, cr.status, cr.parent_revision_id
      INTO definition_id, category_status, category_parent_id
      FROM catalog_categoryattribute ca
      JOIN catalog_categoryrevision cr ON cr.id = ca.category_revision_id
     WHERE ca.id = NEW.category_attribute_id
     FOR UPDATE OF cr;

    SELECT c.attribute_definition_id, c.id
      INTO choice_definition_id, choice_identity_id
      FROM catalog_attributechoicerevision r
      JOIN catalog_attributechoice c ON c.id = r.attribute_choice_id
     WHERE r.id = NEW.choice_revision_id
       AND r.status = 'PUBLISHED'
       AND r.is_active = true;

    IF category_status IS DISTINCT FROM 'DRAFT'
       OR choice_definition_id IS DISTINCT FROM definition_id THEN
        RAISE EXCEPTION 'Invalid CategoryAttributeChoice';
    END IF;

    IF category_parent_id IS NOT NULL THEN
        SELECT effective.category_attribute_id, effective.allowed_choice_mode
          INTO inherited_config_id, inherited_choice_mode
          FROM catalog_effective_category_attribute(
              category_parent_id, definition_id
          ) effective;

        IF inherited_config_id IS NOT NULL
           AND inherited_choice_mode = 'RESTRICTED'
           AND NOT EXISTS (
               SELECT 1
                 FROM catalog_categoryattributechoice parent_allowed
                 JOIN catalog_attributechoicerevision parent_choice_revision
                   ON parent_choice_revision.id = parent_allowed.choice_revision_id
                 JOIN catalog_attributechoice parent_choice
                   ON parent_choice.id = parent_choice_revision.attribute_choice_id
                WHERE parent_allowed.category_attribute_id = inherited_config_id
                  AND parent_choice.id = choice_identity_id
           ) THEN
            RAISE EXCEPTION 'A child CategoryRevision may only narrow inherited allowed choices';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER catalog_category_attribute_choice_integrity_guard
BEFORE INSERT OR UPDATE OR DELETE ON catalog_categoryattributechoice
FOR EACH ROW EXECUTE FUNCTION catalog_category_attribute_choice_integrity_guard_fn();


CREATE OR REPLACE FUNCTION catalog_category_revision_choice_publication_guard_fn()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.status = 'PUBLISHED' THEN
        IF EXISTS (
            SELECT 1
              FROM catalog_categoryattribute ca
             WHERE ca.category_revision_id = NEW.id
               AND ca.allowed_choice_mode = 'RESTRICTED'
               AND NOT EXISTS (
                   SELECT 1 FROM catalog_categoryattributechoice allowed
                    WHERE allowed.category_attribute_id = ca.id
               )
        ) THEN
            RAISE EXCEPTION 'A published CategoryRevision cannot contain an empty restricted-choice set';
        END IF;
        IF EXISTS (
            SELECT 1
              FROM catalog_categoryattribute ca
              JOIN catalog_categoryattributechoice allowed
                ON allowed.category_attribute_id = ca.id
             WHERE ca.category_revision_id = NEW.id
               AND ca.allowed_choice_mode = 'ALL'
        ) THEN
            RAISE EXCEPTION 'ALL choice mode cannot contain explicit allowed-choice rows';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER catalog_category_revision_choice_publication_guard
BEFORE INSERT OR UPDATE OF status ON catalog_categoryrevision
FOR EACH ROW EXECUTE FUNCTION catalog_category_revision_choice_publication_guard_fn();


CREATE OR REPLACE FUNCTION catalog_validate_required_attribute_values_fn()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    expected_scope varchar(12);
    category_revision_id bigint;
    config record;
    has_value boolean;
    has_choice boolean;
BEGIN
    IF NEW.status IS DISTINCT FROM 'PUBLISHED' THEN
        RETURN NEW;
    END IF;

    IF TG_TABLE_NAME = 'catalog_productrevision' THEN
        expected_scope := 'PRODUCT';
        category_revision_id := NEW.category_revision_id;
    ELSIF TG_TABLE_NAME = 'catalog_productmodelrevision' THEN
        expected_scope := 'MODEL';
        SELECT pr.category_revision_id INTO category_revision_id
          FROM catalog_productrevision pr
         WHERE pr.id = NEW.product_revision_id;
    ELSE
        expected_scope := 'VARIANT';
        SELECT pr.category_revision_id INTO category_revision_id
          FROM catalog_productrevision pr
         WHERE pr.id = NEW.product_revision_id;
    END IF;

    PERFORM 1
      FROM catalog_categoryrevision cr
     WHERE cr.id = category_revision_id
     FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Published revision has no valid CategoryRevision';
    END IF;

    FOR config IN
        WITH RECURSIVE category_chain(id, parent_revision_id, depth, path) AS (
            SELECT id, parent_revision_id, 0, ARRAY[id]
              FROM catalog_categoryrevision
             WHERE id = category_revision_id
            UNION ALL
            SELECT parent.id, parent.parent_revision_id, child.depth + 1, child.path || parent.id
              FROM catalog_categoryrevision parent
              JOIN category_chain child ON parent.id = child.parent_revision_id
             WHERE NOT parent.id = ANY(child.path)
        ),
        effective_configs AS (
            SELECT DISTINCT ON (ca.attribute_definition_id)
                   ca.attribute_definition_id,
                   ca.attribute_definition_revision_id,
                   ca.is_enabled,
                   ca.is_required
              FROM category_chain chain
              JOIN catalog_categoryattribute ca ON ca.category_revision_id = chain.id
             ORDER BY ca.attribute_definition_id, chain.depth
        )
        SELECT ec.attribute_definition_id,
               ec.attribute_definition_revision_id,
               d.data_type
          FROM effective_configs ec
          JOIN catalog_attributedefinition d ON d.id = ec.attribute_definition_id
         WHERE ec.is_enabled = true
           AND ec.is_required = true
           AND d.scope = expected_scope
    LOOP
        IF TG_TABLE_NAME = 'catalog_productrevision' THEN
            SELECT EXISTS (
                SELECT 1 FROM catalog_productattributevalue v
                 WHERE v.product_revision_id = NEW.id
                   AND v.attribute_definition_revision_id = config.attribute_definition_revision_id
            ) INTO has_value;
            IF config.data_type IN ('SINGLE_CHOICE', 'MULTIPLE_CHOICE') THEN
                SELECT EXISTS (
                    SELECT 1
                      FROM catalog_attributevaluechoice choice_value
                      JOIN catalog_productattributevalue v ON v.id = choice_value.product_value_id
                     WHERE v.product_revision_id = NEW.id
                       AND v.attribute_definition_revision_id = config.attribute_definition_revision_id
                ) INTO has_choice;
            END IF;
        ELSIF TG_TABLE_NAME = 'catalog_productmodelrevision' THEN
            SELECT EXISTS (
                SELECT 1 FROM catalog_productmodelattributevalue v
                 WHERE v.product_model_revision_id = NEW.id
                   AND v.attribute_definition_revision_id = config.attribute_definition_revision_id
            ) INTO has_value;
            IF config.data_type IN ('SINGLE_CHOICE', 'MULTIPLE_CHOICE') THEN
                SELECT EXISTS (
                    SELECT 1
                      FROM catalog_attributevaluechoice choice_value
                      JOIN catalog_productmodelattributevalue v ON v.id = choice_value.product_model_value_id
                     WHERE v.product_model_revision_id = NEW.id
                       AND v.attribute_definition_revision_id = config.attribute_definition_revision_id
                ) INTO has_choice;
            END IF;
        ELSE
            SELECT EXISTS (
                SELECT 1 FROM catalog_productvariantattributevalue v
                 WHERE v.product_variant_revision_id = NEW.id
                   AND v.attribute_definition_revision_id = config.attribute_definition_revision_id
            ) INTO has_value;
            IF config.data_type IN ('SINGLE_CHOICE', 'MULTIPLE_CHOICE') THEN
                SELECT EXISTS (
                    SELECT 1
                      FROM catalog_attributevaluechoice choice_value
                      JOIN catalog_productvariantattributevalue v ON v.id = choice_value.product_variant_value_id
                     WHERE v.product_variant_revision_id = NEW.id
                       AND v.attribute_definition_revision_id = config.attribute_definition_revision_id
                ) INTO has_choice;
            END IF;
        END IF;

        IF NOT COALESCE(has_value, false) THEN
            RAISE EXCEPTION 'Required catalog attribute % is missing for published % revision',
                config.attribute_definition_id, expected_scope;
        END IF;
        IF config.data_type IN ('SINGLE_CHOICE', 'MULTIPLE_CHOICE')
           AND NOT COALESCE(has_choice, false) THEN
            RAISE EXCEPTION 'Required choice attribute % has no selected choice',
                config.attribute_definition_id;
        END IF;
    END LOOP;

    RETURN NEW;
END;
$$;

CREATE TRIGGER catalog_product_required_attribute_values_guard
BEFORE INSERT OR UPDATE OF status ON catalog_productrevision
FOR EACH ROW EXECUTE FUNCTION catalog_validate_required_attribute_values_fn();
CREATE TRIGGER catalog_model_required_attribute_values_guard
BEFORE INSERT OR UPDATE OF status ON catalog_productmodelrevision
FOR EACH ROW EXECUTE FUNCTION catalog_validate_required_attribute_values_fn();
CREATE TRIGGER catalog_variant_required_attribute_values_guard
BEFORE INSERT OR UPDATE OF status ON catalog_productvariantrevision
FOR EACH ROW EXECUTE FUNCTION catalog_validate_required_attribute_values_fn();
""";


REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS catalog_variant_required_attribute_values_guard ON catalog_productvariantrevision;
DROP TRIGGER IF EXISTS catalog_model_required_attribute_values_guard ON catalog_productmodelrevision;
DROP TRIGGER IF EXISTS catalog_product_required_attribute_values_guard ON catalog_productrevision;
DROP FUNCTION IF EXISTS catalog_validate_required_attribute_values_fn();

DROP TRIGGER IF EXISTS catalog_category_revision_choice_publication_guard ON catalog_categoryrevision;
DROP FUNCTION IF EXISTS catalog_category_revision_choice_publication_guard_fn();

DROP TRIGGER IF EXISTS catalog_category_attribute_choice_integrity_guard ON catalog_categoryattributechoice;
DROP FUNCTION IF EXISTS catalog_category_attribute_choice_integrity_guard_fn();

DROP TRIGGER IF EXISTS catalog_category_attribute_integrity_guard ON catalog_categoryattribute;
DROP FUNCTION IF EXISTS catalog_category_attribute_integrity_guard_fn();

DROP TRIGGER IF EXISTS catalog_attribute_value_choice_integrity_guard ON catalog_attributevaluechoice;
DROP FUNCTION IF EXISTS catalog_attribute_value_choice_integrity_guard_fn();

DROP TRIGGER IF EXISTS catalog_variant_attr_value_integrity_guard ON catalog_productvariantattributevalue;
DROP TRIGGER IF EXISTS catalog_model_attr_value_integrity_guard ON catalog_productmodelattributevalue;
DROP TRIGGER IF EXISTS catalog_product_attr_value_integrity_guard ON catalog_productattributevalue;
DROP FUNCTION IF EXISTS catalog_attribute_value_integrity_guard_fn();

DROP FUNCTION IF EXISTS catalog_effective_category_attribute(bigint, bigint);
"""


class Migration(migrations.Migration):
    dependencies = [("catalog", "0008_typed_attribute_values")]
    operations = [migrations.RunSQL(FORWARD_SQL, REVERSE_SQL)]
