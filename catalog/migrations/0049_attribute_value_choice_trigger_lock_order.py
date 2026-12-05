from django.db import migrations


FORWARD_SQL = r"""
-- AttributeValueChoice INSERT has two BEFORE triggers. Both must acquire the
-- same parent-first owner chain before the AttributeValue row. The cardinality
-- trigger name sorts first, so it must not take the value lock independently.
CREATE OR REPLACE FUNCTION catalog_attribute_value_choice_cardinality_guard_fn()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    value_id bigint;
    owner_revision_id bigint;
    product_revision_id bigint;
    discovered_product_revision_id bigint;
    category_revision_id bigint;
    locked_category_revision_id bigint;
    definition_revision_id bigint;
    data_type varchar(20);
    max_choices integer;
    selected_count bigint;
    owner_scope varchar(12);
BEGIN
    IF (CASE WHEN NEW.product_value_id IS NULL THEN 0 ELSE 1 END)
       + (CASE WHEN NEW.product_model_value_id IS NULL THEN 0 ELSE 1 END)
       + (CASE WHEN NEW.product_variant_value_id IS NULL THEN 0 ELSE 1 END) <> 1 THEN
        RAISE EXCEPTION 'Exactly one attribute value owner is required';
    END IF;

    IF NEW.product_value_id IS NOT NULL THEN
        value_id := NEW.product_value_id;
        SELECT v.product_revision_id INTO owner_revision_id
          FROM catalog_productattributevalue v WHERE v.id = value_id;
        product_revision_id := owner_revision_id;
        owner_scope := 'PRODUCT';
        SELECT pr.category_revision_id INTO category_revision_id
          FROM catalog_productrevision pr WHERE pr.id = product_revision_id;
    ELSIF NEW.product_model_value_id IS NOT NULL THEN
        value_id := NEW.product_model_value_id;
        SELECT v.product_model_revision_id INTO owner_revision_id
          FROM catalog_productmodelattributevalue v WHERE v.id = value_id;
        owner_scope := 'MODEL';
        SELECT mr.product_revision_id INTO product_revision_id
          FROM catalog_productmodelrevision mr WHERE mr.id = owner_revision_id;
        SELECT pr.category_revision_id INTO category_revision_id
          FROM catalog_productrevision pr WHERE pr.id = product_revision_id;
    ELSE
        value_id := NEW.product_variant_value_id;
        SELECT v.product_variant_revision_id INTO owner_revision_id
          FROM catalog_productvariantattributevalue v WHERE v.id = value_id;
        owner_scope := 'VARIANT';
        SELECT vr.product_revision_id INTO product_revision_id
          FROM catalog_productvariantrevision vr WHERE vr.id = owner_revision_id;
        SELECT pr.category_revision_id INTO category_revision_id
          FROM catalog_productrevision pr WHERE pr.id = product_revision_id;
    END IF;

    IF product_revision_id IS NULL OR category_revision_id IS NULL THEN
        RAISE EXCEPTION 'Attribute value owner revision chain does not exist';
    END IF;

    PERFORM 1 FROM catalog_categoryrevision
     WHERE id = category_revision_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Attribute value owner has no valid CategoryRevision';
    END IF;

    SELECT pr.category_revision_id INTO locked_category_revision_id
      FROM catalog_productrevision pr
     WHERE pr.id = product_revision_id FOR UPDATE;
    IF NOT FOUND OR locked_category_revision_id IS DISTINCT FROM category_revision_id THEN
        RAISE EXCEPTION 'Attribute value ProductRevision category pin changed during lock acquisition';
    END IF;

    IF owner_scope = 'MODEL' THEN
        SELECT mr.product_revision_id INTO discovered_product_revision_id
          FROM catalog_productmodelrevision mr
         WHERE mr.id = owner_revision_id FOR UPDATE;
    ELSIF owner_scope = 'VARIANT' THEN
        SELECT vr.product_revision_id INTO discovered_product_revision_id
          FROM catalog_productvariantrevision vr
         WHERE vr.id = owner_revision_id FOR UPDATE;
    ELSE
        discovered_product_revision_id := product_revision_id;
    END IF;
    IF discovered_product_revision_id IS DISTINCT FROM product_revision_id THEN
        RAISE EXCEPTION 'Attribute value owner parent changed during lock acquisition';
    END IF;

    IF owner_scope = 'PRODUCT' THEN
        SELECT attribute_definition_revision_id INTO definition_revision_id
          FROM catalog_productattributevalue
         WHERE id = value_id FOR UPDATE;
    ELSIF owner_scope = 'MODEL' THEN
        SELECT attribute_definition_revision_id INTO definition_revision_id
          FROM catalog_productmodelattributevalue
         WHERE id = value_id FOR UPDATE;
    ELSE
        SELECT attribute_definition_revision_id INTO definition_revision_id
          FROM catalog_productvariantattributevalue
         WHERE id = value_id FOR UPDATE;
    END IF;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Attribute value owner does not exist';
    END IF;

    SELECT d.data_type, r.max_choices
      INTO data_type, max_choices
      FROM catalog_attributedefinitionrevision r
      JOIN catalog_attributedefinition d ON d.id = r.attribute_definition_id
     WHERE r.id = definition_revision_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Attribute definition revision does not exist';
    END IF;

    IF owner_scope = 'PRODUCT' THEN
        SELECT COUNT(*) INTO selected_count
          FROM catalog_attributevaluechoice WHERE product_value_id = value_id;
    ELSIF owner_scope = 'MODEL' THEN
        SELECT COUNT(*) INTO selected_count
          FROM catalog_attributevaluechoice WHERE product_model_value_id = value_id;
    ELSE
        SELECT COUNT(*) INTO selected_count
          FROM catalog_attributevaluechoice WHERE product_variant_value_id = value_id;
    END IF;

    IF data_type = 'SINGLE_CHOICE' AND selected_count >= 1 THEN
        RAISE EXCEPTION 'Single-choice attributes accept exactly one selection';
    END IF;
    IF max_choices IS NOT NULL AND selected_count >= max_choices THEN
        RAISE EXCEPTION 'Maximum selected choices exceeded';
    END IF;
    RETURN NEW;
END;
$$;


CREATE OR REPLACE FUNCTION catalog_attribute_value_choice_integrity_guard_fn()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    value_id bigint;
    owner_revision_id bigint;
    product_revision_id bigint;
    discovered_product_revision_id bigint;
    category_revision_id bigint;
    locked_category_revision_id bigint;
    definition_revision_id bigint;
    definition_id bigint;
    config_id bigint;
    pinned_definition_revision_id bigint;
    config_enabled boolean;
    choice_mode varchar(12);
    selected_choice_definition_id bigint;
    selected_choice_status varchar(12);
    selected_choice_active boolean;
    owner_status varchar(12);
    owner_scope varchar(12);
BEGIN
    IF TG_OP = 'UPDATE' THEN
        RAISE EXCEPTION 'Attribute value selections are immutable; delete and recreate the selection';
    END IF;

    IF TG_OP = 'DELETE' THEN
        IF OLD.product_value_id IS NOT NULL THEN
            value_id := OLD.product_value_id;
            SELECT v.product_revision_id INTO owner_revision_id
              FROM catalog_productattributevalue v WHERE v.id = value_id;
            product_revision_id := owner_revision_id;
            owner_scope := 'PRODUCT';
            SELECT pr.category_revision_id INTO category_revision_id
              FROM catalog_productrevision pr WHERE pr.id = product_revision_id;
        ELSIF OLD.product_model_value_id IS NOT NULL THEN
            value_id := OLD.product_model_value_id;
            SELECT v.product_model_revision_id INTO owner_revision_id
              FROM catalog_productmodelattributevalue v WHERE v.id = value_id;
            owner_scope := 'MODEL';
            SELECT mr.product_revision_id INTO product_revision_id
              FROM catalog_productmodelrevision mr WHERE mr.id = owner_revision_id;
            SELECT pr.category_revision_id INTO category_revision_id
              FROM catalog_productrevision pr WHERE pr.id = product_revision_id;
        ELSIF OLD.product_variant_value_id IS NOT NULL THEN
            value_id := OLD.product_variant_value_id;
            SELECT v.product_variant_revision_id INTO owner_revision_id
              FROM catalog_productvariantattributevalue v WHERE v.id = value_id;
            owner_scope := 'VARIANT';
            SELECT vr.product_revision_id INTO product_revision_id
              FROM catalog_productvariantrevision vr WHERE vr.id = owner_revision_id;
            SELECT pr.category_revision_id INTO category_revision_id
              FROM catalog_productrevision pr WHERE pr.id = product_revision_id;
        ELSE
            RAISE EXCEPTION 'Exactly one attribute value owner is required';
        END IF;
    ELSE
        IF (CASE WHEN NEW.product_value_id IS NULL THEN 0 ELSE 1 END)
           + (CASE WHEN NEW.product_model_value_id IS NULL THEN 0 ELSE 1 END)
           + (CASE WHEN NEW.product_variant_value_id IS NULL THEN 0 ELSE 1 END) <> 1 THEN
            RAISE EXCEPTION 'Exactly one attribute value owner is required';
        END IF;
        IF NEW.product_value_id IS NOT NULL THEN
            value_id := NEW.product_value_id;
            SELECT v.product_revision_id INTO owner_revision_id
              FROM catalog_productattributevalue v WHERE v.id = value_id;
            product_revision_id := owner_revision_id;
            owner_scope := 'PRODUCT';
            SELECT pr.category_revision_id INTO category_revision_id
              FROM catalog_productrevision pr WHERE pr.id = product_revision_id;
        ELSIF NEW.product_model_value_id IS NOT NULL THEN
            value_id := NEW.product_model_value_id;
            SELECT v.product_model_revision_id INTO owner_revision_id
          FROM catalog_productmodelattributevalue v WHERE v.id = value_id;
            owner_scope := 'MODEL';
            SELECT mr.product_revision_id INTO product_revision_id
              FROM catalog_productmodelrevision mr WHERE mr.id = owner_revision_id;
            SELECT pr.category_revision_id INTO category_revision_id
              FROM catalog_productrevision pr WHERE pr.id = product_revision_id;
        ELSE
            value_id := NEW.product_variant_value_id;
            SELECT v.product_variant_revision_id INTO owner_revision_id
          FROM catalog_productvariantattributevalue v WHERE v.id = value_id;
            owner_scope := 'VARIANT';
            SELECT vr.product_revision_id INTO product_revision_id
              FROM catalog_productvariantrevision vr WHERE vr.id = owner_revision_id;
            SELECT pr.category_revision_id INTO category_revision_id
              FROM catalog_productrevision pr WHERE pr.id = product_revision_id;
        END IF;
    END IF;

    IF product_revision_id IS NULL OR category_revision_id IS NULL THEN
        RAISE EXCEPTION 'Attribute value owner revision chain does not exist';
    END IF;

    PERFORM 1 FROM catalog_categoryrevision
     WHERE id = category_revision_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Choice value owner has no valid CategoryRevision';
    END IF;

    SELECT pr.category_revision_id INTO locked_category_revision_id
      FROM catalog_productrevision pr
     WHERE pr.id = product_revision_id FOR UPDATE;
    IF NOT FOUND OR locked_category_revision_id IS DISTINCT FROM category_revision_id THEN
        RAISE EXCEPTION 'Choice value ProductRevision category pin changed during lock acquisition';
    END IF;

    IF owner_scope = 'MODEL' THEN
        SELECT mr.status, mr.product_revision_id
          INTO owner_status, discovered_product_revision_id
          FROM catalog_productmodelrevision mr
         WHERE mr.id = owner_revision_id FOR UPDATE;
    ELSIF owner_scope = 'VARIANT' THEN
        SELECT vr.status, vr.product_revision_id
          INTO owner_status, discovered_product_revision_id
          FROM catalog_productvariantrevision vr
         WHERE vr.id = owner_revision_id FOR UPDATE;
    ELSE
        SELECT pr.status INTO owner_status
          FROM catalog_productrevision pr
         WHERE pr.id = owner_revision_id;
        discovered_product_revision_id := owner_revision_id;
    END IF;
    IF NOT FOUND OR discovered_product_revision_id IS DISTINCT FROM product_revision_id THEN
        RAISE EXCEPTION 'Attribute value owner parent changed during lock acquisition';
    END IF;

    IF owner_scope = 'PRODUCT' THEN
        SELECT attribute_definition_revision_id INTO definition_revision_id
          FROM catalog_productattributevalue
         WHERE id = value_id FOR UPDATE;
    ELSIF owner_scope = 'MODEL' THEN
        SELECT attribute_definition_revision_id INTO definition_revision_id
          FROM catalog_productmodelattributevalue
         WHERE id = value_id FOR UPDATE;
    ELSE
        SELECT attribute_definition_revision_id INTO definition_revision_id
          FROM catalog_productvariantattributevalue
         WHERE id = value_id FOR UPDATE;
    END IF;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Attribute value owner does not exist';
    END IF;

    IF owner_status IS DISTINCT FROM 'DRAFT' THEN
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'Published revision choices are immutable';
        END IF;
        RAISE EXCEPTION 'Choices can only be added to values owned by draft revisions';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;

    SELECT attribute_definition_id INTO definition_id
      FROM catalog_attributedefinitionrevision
     WHERE id = definition_revision_id AND status = 'PUBLISHED';

    SELECT effective.category_attribute_id,
           effective.attribute_definition_revision_id,
           effective.is_enabled,
           effective.allowed_choice_mode
      INTO config_id, pinned_definition_revision_id, config_enabled, choice_mode
      FROM catalog_effective_category_attribute(category_revision_id, definition_id) effective;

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
"""

# Restore the historical trigger bodies if this migration is reversed.
REVERSE_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_attribute_value_choice_cardinality_guard_fn()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    definition_revision_id bigint;
    data_type varchar(20);
    max_choices integer;
    selected_count bigint;
BEGIN
    IF NEW.product_value_id IS NOT NULL THEN
        SELECT attribute_definition_revision_id INTO definition_revision_id
          FROM catalog_productattributevalue WHERE id = NEW.product_value_id FOR UPDATE;
        IF NOT FOUND THEN RAISE EXCEPTION 'Attribute value owner does not exist'; END IF;
        SELECT COUNT(*) INTO selected_count FROM catalog_attributevaluechoice WHERE product_value_id = NEW.product_value_id;
    ELSIF NEW.product_model_value_id IS NOT NULL THEN
        SELECT attribute_definition_revision_id INTO definition_revision_id
          FROM catalog_productmodelattributevalue WHERE id = NEW.product_model_value_id FOR UPDATE;
        IF NOT FOUND THEN RAISE EXCEPTION 'Attribute value owner does not exist'; END IF;
        SELECT COUNT(*) INTO selected_count FROM catalog_attributevaluechoice WHERE product_model_value_id = NEW.product_model_value_id;
    ELSIF NEW.product_variant_value_id IS NOT NULL THEN
        SELECT attribute_definition_revision_id INTO definition_revision_id
          FROM catalog_productvariantattributevalue WHERE id = NEW.product_variant_value_id FOR UPDATE;
        IF NOT FOUND THEN RAISE EXCEPTION 'Attribute value owner does not exist'; END IF;
        SELECT COUNT(*) INTO selected_count FROM catalog_attributevaluechoice WHERE product_variant_value_id = NEW.product_variant_value_id;
    ELSE
        RAISE EXCEPTION 'Exactly one attribute value owner is required';
    END IF;
    SELECT d.data_type, r.max_choices INTO data_type, max_choices
      FROM catalog_attributedefinitionrevision r
      JOIN catalog_attributedefinition d ON d.id = r.attribute_definition_id
     WHERE r.id = definition_revision_id;
    IF NOT FOUND THEN RAISE EXCEPTION 'Attribute definition revision does not exist'; END IF;
    IF data_type = 'SINGLE_CHOICE' AND selected_count >= 1 THEN
        RAISE EXCEPTION 'Single-choice attributes accept exactly one selection';
    END IF;
    IF max_choices IS NOT NULL AND selected_count >= max_choices THEN
        RAISE EXCEPTION 'Maximum selected choices exceeded';
    END IF;
    RETURN NEW;
END;
$$;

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
             WHERE v.id = OLD.product_value_id FOR UPDATE OF v, r;
        ELSIF OLD.product_model_value_id IS NOT NULL THEN
            SELECT r.status INTO owner_status
              FROM catalog_productmodelattributevalue v
              JOIN catalog_productmodelrevision r ON r.id = v.product_model_revision_id
             WHERE v.id = OLD.product_model_value_id FOR UPDATE OF v, r;
        ELSE
            SELECT r.status INTO owner_status
              FROM catalog_productvariantattributevalue v
              JOIN catalog_productvariantrevision r ON r.id = v.product_variant_revision_id
             WHERE v.id = OLD.product_variant_value_id FOR UPDATE OF v, r;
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
         WHERE v.id = NEW.product_value_id FOR UPDATE OF v, r;
    ELSIF NEW.product_model_value_id IS NOT NULL THEN
        SELECT mr.status, pr.category_revision_id, v.attribute_definition_revision_id
          INTO owner_status, category_revision_id, definition_revision_id
          FROM catalog_productmodelattributevalue v
          JOIN catalog_productmodelrevision mr ON mr.id = v.product_model_revision_id
          JOIN catalog_productrevision pr ON pr.id = mr.product_revision_id
         WHERE v.id = NEW.product_model_value_id FOR UPDATE OF v, mr, pr;
    ELSE
        SELECT vr.status, pr.category_revision_id, v.attribute_definition_revision_id
          INTO owner_status, category_revision_id, definition_revision_id
          FROM catalog_productvariantattributevalue v
          JOIN catalog_productvariantrevision vr ON vr.id = v.product_variant_revision_id
          JOIN catalog_productrevision pr ON pr.id = vr.product_revision_id
         WHERE v.id = NEW.product_variant_value_id FOR UPDATE OF v, vr, pr;
    END IF;
    IF owner_status IS DISTINCT FROM 'DRAFT' THEN
        RAISE EXCEPTION 'Choices can only be added to values owned by draft revisions';
    END IF;
    PERFORM 1 FROM catalog_categoryrevision WHERE id = category_revision_id FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Choice value owner has no valid CategoryRevision'; END IF;
    SELECT attribute_definition_id INTO definition_id
      FROM catalog_attributedefinitionrevision
     WHERE id = definition_revision_id AND status = 'PUBLISHED';
    SELECT effective.category_attribute_id, effective.attribute_definition_revision_id,
           effective.is_enabled, effective.allowed_choice_mode
      INTO config_id, pinned_definition_revision_id, config_enabled, choice_mode
      FROM catalog_effective_category_attribute(category_revision_id, definition_id) effective;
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
           SELECT 1 FROM catalog_categoryattributechoice allowed
            WHERE allowed.category_attribute_id = config_id
              AND allowed.choice_revision_id = NEW.choice_revision_id
       ) THEN
        RAISE EXCEPTION 'Selected choice is outside the effective category allowed-choice set';
    END IF;
    RETURN NEW;
END;
$$;
"""


class Migration(migrations.Migration):
    dependencies = [("catalog", "0048_attribute_value_trigger_lock_order")]
    operations = [migrations.RunSQL(sql=FORWARD_SQL, reverse_sql=REVERSE_SQL)]
