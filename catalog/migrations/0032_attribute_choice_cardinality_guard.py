from django.db import migrations


FORWARD_SQL = r"""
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
    -- Serialize all additions for one attribute value before counting. This
    -- prevents concurrent inserts from exceeding SINGLE_CHOICE/max_choices.
    IF NEW.product_value_id IS NOT NULL THEN
        SELECT attribute_definition_revision_id
          INTO definition_revision_id
          FROM catalog_productattributevalue
         WHERE id = NEW.product_value_id
         FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Attribute value owner does not exist';
        END IF;
        SELECT COUNT(*) INTO selected_count
          FROM catalog_attributevaluechoice
         WHERE product_value_id = NEW.product_value_id;
    ELSIF NEW.product_model_value_id IS NOT NULL THEN
        SELECT attribute_definition_revision_id
          INTO definition_revision_id
          FROM catalog_productmodelattributevalue
         WHERE id = NEW.product_model_value_id
         FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Attribute value owner does not exist';
        END IF;
        SELECT COUNT(*) INTO selected_count
          FROM catalog_attributevaluechoice
         WHERE product_model_value_id = NEW.product_model_value_id;
    ELSIF NEW.product_variant_value_id IS NOT NULL THEN
        SELECT attribute_definition_revision_id
          INTO definition_revision_id
          FROM catalog_productvariantattributevalue
         WHERE id = NEW.product_variant_value_id
         FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Attribute value owner does not exist';
        END IF;
        SELECT COUNT(*) INTO selected_count
          FROM catalog_attributevaluechoice
         WHERE product_variant_value_id = NEW.product_variant_value_id;
    ELSE
        RAISE EXCEPTION 'Exactly one attribute value owner is required';
    END IF;

    SELECT d.data_type, r.max_choices
      INTO data_type, max_choices
      FROM catalog_attributedefinitionrevision r
      JOIN catalog_attributedefinition d ON d.id = r.attribute_definition_id
     WHERE r.id = definition_revision_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Attribute definition revision does not exist';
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

CREATE TRIGGER catalog_attribute_value_choice_cardinality_guard
BEFORE INSERT ON catalog_attributevaluechoice
FOR EACH ROW EXECUTE FUNCTION catalog_attribute_value_choice_cardinality_guard_fn();
"""

REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS catalog_attribute_value_choice_cardinality_guard
    ON catalog_attributevaluechoice;
DROP FUNCTION IF EXISTS catalog_attribute_value_choice_cardinality_guard_fn();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0031_catalog_editor_media_permission"),
    ]

    operations = [
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]
