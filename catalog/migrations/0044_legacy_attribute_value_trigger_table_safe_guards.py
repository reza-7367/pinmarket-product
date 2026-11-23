from django.db import migrations


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION catalog_attribute_value_guard_fn() RETURNS trigger AS $$
DECLARE
    owner_status varchar(12);
    scope_value varchar(12);
    expected_scope varchar(12);
    data_type varchar(20);
    revision_status varchar(12);
    populated integer;
BEGIN
    IF TG_TABLE_NAME='catalog_productattributevalue' THEN
        SELECT status INTO owner_status FROM catalog_productrevision WHERE id=CASE WHEN TG_OP='DELETE' THEN OLD.product_revision_id ELSE NEW.product_revision_id END;
        expected_scope := 'PRODUCT';
    ELSIF TG_TABLE_NAME='catalog_productmodelattributevalue' THEN
        SELECT status INTO owner_status FROM catalog_productmodelrevision WHERE id=CASE WHEN TG_OP='DELETE' THEN OLD.product_model_revision_id ELSE NEW.product_model_revision_id END;
        expected_scope := 'MODEL';
    ELSE
        SELECT status INTO owner_status FROM catalog_productvariantrevision WHERE id=CASE WHEN TG_OP='DELETE' THEN OLD.product_variant_revision_id ELSE NEW.product_variant_revision_id END;
        expected_scope := 'VARIANT';
    END IF;
    IF TG_OP='DELETE' THEN
        IF owner_status IS DISTINCT FROM 'DRAFT' THEN RAISE EXCEPTION 'Published revision attribute values are immutable'; END IF;
        RETURN OLD;
    END IF;
    IF TG_OP='UPDATE' THEN
        IF TG_TABLE_NAME='catalog_productattributevalue' THEN
            IF NEW.product_revision_id IS DISTINCT FROM OLD.product_revision_id
               OR NEW.attribute_definition_revision_id IS DISTINCT FROM OLD.attribute_definition_revision_id THEN
                RAISE EXCEPTION 'Attribute value owner and definition revision are immutable';
            END IF;
        END IF;
        IF TG_TABLE_NAME='catalog_productmodelattributevalue' THEN
            IF NEW.product_model_revision_id IS DISTINCT FROM OLD.product_model_revision_id
               OR NEW.attribute_definition_revision_id IS DISTINCT FROM OLD.attribute_definition_revision_id THEN
                RAISE EXCEPTION 'Attribute value owner and definition revision are immutable';
            END IF;
        END IF;
        IF TG_TABLE_NAME='catalog_productvariantattributevalue' THEN
            IF NEW.product_variant_revision_id IS DISTINCT FROM OLD.product_variant_revision_id
               OR NEW.attribute_definition_revision_id IS DISTINCT FROM OLD.attribute_definition_revision_id THEN
                RAISE EXCEPTION 'Attribute value owner and definition revision are immutable';
            END IF;
        END IF;
    END IF;
    IF owner_status IS DISTINCT FROM 'DRAFT' THEN RAISE EXCEPTION 'Attribute values can only be written to draft revisions'; END IF;
    SELECT d.scope,d.data_type,r.status INTO scope_value,data_type,revision_status
      FROM catalog_attributedefinitionrevision r JOIN catalog_attributedefinition d ON d.id=r.attribute_definition_id
     WHERE r.id=NEW.attribute_definition_revision_id;
    IF revision_status IS DISTINCT FROM 'PUBLISHED' OR scope_value IS DISTINCT FROM expected_scope THEN
        RAISE EXCEPTION 'Attribute definition revision is unpublished or has the wrong scope';
    END IF;
    populated := (CASE WHEN NEW.text_value IS NULL THEN 0 ELSE 1 END)
       +(CASE WHEN NEW.integer_value IS NULL THEN 0 ELSE 1 END)
       +(CASE WHEN NEW.decimal_value IS NULL THEN 0 ELSE 1 END)
       +(CASE WHEN NEW.boolean_value IS NULL THEN 0 ELSE 1 END)
       +(CASE WHEN NEW.date_value IS NULL THEN 0 ELSE 1 END);
    IF data_type IN ('SINGLE_CHOICE','MULTIPLE_CHOICE') THEN
        IF populated<>0 THEN RAISE EXCEPTION 'Choice values cannot contain scalar payload'; END IF;
    ELSIF populated<>1
       OR (data_type='TEXT' AND NEW.text_value IS NULL)
       OR (data_type='INTEGER' AND NEW.integer_value IS NULL)
       OR (data_type='DECIMAL' AND NEW.decimal_value IS NULL)
       OR (data_type='BOOLEAN' AND NEW.boolean_value IS NULL)
       OR (data_type='DATE' AND NEW.date_value IS NULL) THEN
        RAISE EXCEPTION 'Exactly one payload matching the attribute data type is required';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""


class Migration(migrations.Migration):
    dependencies = [("catalog", "0043_attribute_value_trigger_table_safe_guards")]
    operations = [migrations.RunSQL(FORWARD_SQL, migrations.RunSQL.noop)]
