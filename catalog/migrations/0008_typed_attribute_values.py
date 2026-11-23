from django.db import migrations, models
import django.db.models.deletion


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
        IF TG_TABLE_NAME='catalog_productattributevalue' AND (NEW.product_revision_id<>OLD.product_revision_id OR NEW.attribute_definition_revision_id<>OLD.attribute_definition_revision_id) THEN RAISE EXCEPTION 'Attribute value owner and definition revision are immutable'; END IF;
        IF TG_TABLE_NAME='catalog_productmodelattributevalue' AND (NEW.product_model_revision_id<>OLD.product_model_revision_id OR NEW.attribute_definition_revision_id<>OLD.attribute_definition_revision_id) THEN RAISE EXCEPTION 'Attribute value owner and definition revision are immutable'; END IF;
        IF TG_TABLE_NAME='catalog_productvariantattributevalue' AND (NEW.product_variant_revision_id<>OLD.product_variant_revision_id OR NEW.attribute_definition_revision_id<>OLD.attribute_definition_revision_id) THEN RAISE EXCEPTION 'Attribute value owner and definition revision are immutable'; END IF;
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

CREATE TRIGGER catalog_product_attr_value_guard BEFORE INSERT OR UPDATE OR DELETE ON catalog_productattributevalue FOR EACH ROW EXECUTE FUNCTION catalog_attribute_value_guard_fn();
CREATE TRIGGER catalog_model_attr_value_guard BEFORE INSERT OR UPDATE OR DELETE ON catalog_productmodelattributevalue FOR EACH ROW EXECUTE FUNCTION catalog_attribute_value_guard_fn();
CREATE TRIGGER catalog_variant_attr_value_guard BEFORE INSERT OR UPDATE OR DELETE ON catalog_productvariantattributevalue FOR EACH ROW EXECUTE FUNCTION catalog_attribute_value_guard_fn();

CREATE OR REPLACE FUNCTION catalog_attribute_value_choice_guard_fn() RETURNS trigger AS $$
DECLARE
    definition_revision_id bigint;
    owner_status varchar(12);
    definition_id bigint;
    data_type varchar(20);
    max_choices integer;
    choice_definition_id bigint;
    choice_status varchar(12);
    choice_active boolean;
    selected_count integer;
BEGIN
    IF TG_OP='DELETE' THEN
        IF OLD.product_value_id IS NOT NULL THEN
            SELECT r.status INTO owner_status FROM catalog_productattributevalue v JOIN catalog_productrevision r ON r.id=v.product_revision_id WHERE v.id=OLD.product_value_id;
        ELSIF OLD.product_model_value_id IS NOT NULL THEN
            SELECT r.status INTO owner_status FROM catalog_productmodelattributevalue v JOIN catalog_productmodelrevision r ON r.id=v.product_model_revision_id WHERE v.id=OLD.product_model_value_id;
        ELSE
            SELECT r.status INTO owner_status FROM catalog_productvariantattributevalue v JOIN catalog_productvariantrevision r ON r.id=v.product_variant_revision_id WHERE v.id=OLD.product_variant_value_id;
        END IF;
        IF owner_status IS DISTINCT FROM 'DRAFT' THEN RAISE EXCEPTION 'Published revision choices are immutable'; END IF;
        RETURN OLD;
    END IF;
    IF (CASE WHEN NEW.product_value_id IS NULL THEN 0 ELSE 1 END)+(CASE WHEN NEW.product_model_value_id IS NULL THEN 0 ELSE 1 END)+(CASE WHEN NEW.product_variant_value_id IS NULL THEN 0 ELSE 1 END)<>1 THEN
        RAISE EXCEPTION 'Exactly one attribute value owner is required';
    END IF;
    IF NEW.product_value_id IS NOT NULL THEN
        SELECT v.attribute_definition_revision_id,r.status INTO definition_revision_id,owner_status FROM catalog_productattributevalue v JOIN catalog_productrevision r ON r.id=v.product_revision_id WHERE v.id=NEW.product_value_id FOR UPDATE OF v;
        SELECT count(*) INTO selected_count FROM catalog_attributevaluechoice WHERE product_value_id=NEW.product_value_id;
    ELSIF NEW.product_model_value_id IS NOT NULL THEN
        SELECT v.attribute_definition_revision_id,r.status INTO definition_revision_id,owner_status FROM catalog_productmodelattributevalue v JOIN catalog_productmodelrevision r ON r.id=v.product_model_revision_id WHERE v.id=NEW.product_model_value_id FOR UPDATE OF v;
        SELECT count(*) INTO selected_count FROM catalog_attributevaluechoice WHERE product_model_value_id=NEW.product_model_value_id;
    ELSE
        SELECT v.attribute_definition_revision_id,r.status INTO definition_revision_id,owner_status FROM catalog_productvariantattributevalue v JOIN catalog_productvariantrevision r ON r.id=v.product_variant_revision_id WHERE v.id=NEW.product_variant_value_id FOR UPDATE OF v;
        SELECT count(*) INTO selected_count FROM catalog_attributevaluechoice WHERE product_variant_value_id=NEW.product_variant_value_id;
    END IF;
    IF owner_status IS DISTINCT FROM 'DRAFT' THEN RAISE EXCEPTION 'Choices can only be changed on draft revisions'; END IF;
    SELECT r.attribute_definition_id,d.data_type,r.max_choices INTO definition_id,data_type,max_choices
      FROM catalog_attributedefinitionrevision r JOIN catalog_attributedefinition d ON d.id=r.attribute_definition_id WHERE r.id=definition_revision_id;
    SELECT c.attribute_definition_id,r.status,r.is_active INTO choice_definition_id,choice_status,choice_active
      FROM catalog_attributechoicerevision r JOIN catalog_attributechoice c ON c.id=r.attribute_choice_id WHERE r.id=NEW.choice_revision_id;
    IF data_type NOT IN ('SINGLE_CHOICE','MULTIPLE_CHOICE') OR choice_definition_id IS DISTINCT FROM definition_id OR choice_status IS DISTINCT FROM 'PUBLISHED' OR choice_active IS DISTINCT FROM true THEN
        RAISE EXCEPTION 'Choice must be active, published and owned by the same definition';
    END IF;
    IF data_type='SINGLE_CHOICE' AND selected_count>=1 THEN RAISE EXCEPTION 'Single choice accepts one selection'; END IF;
    IF max_choices IS NOT NULL AND selected_count>=max_choices THEN RAISE EXCEPTION 'Maximum selected choices exceeded'; END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER catalog_attribute_value_choice_guard BEFORE INSERT OR UPDATE OR DELETE ON catalog_attributevaluechoice FOR EACH ROW EXECUTE FUNCTION catalog_attribute_value_choice_guard_fn();
"""

REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS catalog_attribute_value_choice_guard ON catalog_attributevaluechoice;
DROP FUNCTION IF EXISTS catalog_attribute_value_choice_guard_fn();
DROP TRIGGER IF EXISTS catalog_variant_attr_value_guard ON catalog_productvariantattributevalue;
DROP TRIGGER IF EXISTS catalog_model_attr_value_guard ON catalog_productmodelattributevalue;
DROP TRIGGER IF EXISTS catalog_product_attr_value_guard ON catalog_productattributevalue;
DROP FUNCTION IF EXISTS catalog_attribute_value_guard_fn();
"""


class Migration(migrations.Migration):
    dependencies = [("catalog", "0007_alter_attributechoice_options_and_more")]
    operations = [
        migrations.CreateModel(name="ProductAttributeValue", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("text_value", models.TextField(blank=True, null=True)),
            ("integer_value", models.BigIntegerField(blank=True, null=True)),
            ("decimal_value", models.DecimalField(blank=True, decimal_places=6, max_digits=18, null=True)),
            ("boolean_value", models.BooleanField(blank=True, null=True)),
            ("date_value", models.DateField(blank=True, null=True)),
            ("attribute_definition_revision", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="%(class)s_values", to="catalog.attributedefinitionrevision")),
            ("product_revision", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="attribute_values", to="catalog.productrevision")),
        ], options={"ordering": ("product_revision_id", "attribute_definition_revision_id")}),
        migrations.CreateModel(name="ProductModelAttributeValue", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("text_value", models.TextField(blank=True, null=True)),
            ("integer_value", models.BigIntegerField(blank=True, null=True)),
            ("decimal_value", models.DecimalField(blank=True, decimal_places=6, max_digits=18, null=True)),
            ("boolean_value", models.BooleanField(blank=True, null=True)),
            ("date_value", models.DateField(blank=True, null=True)),
            ("attribute_definition_revision", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="%(class)s_values", to="catalog.attributedefinitionrevision")),
            ("product_model_revision", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="attribute_values", to="catalog.productmodelrevision")),
        ], options={"ordering": ("product_model_revision_id", "attribute_definition_revision_id")}),
        migrations.CreateModel(name="ProductVariantAttributeValue", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("text_value", models.TextField(blank=True, null=True)),
            ("integer_value", models.BigIntegerField(blank=True, null=True)),
            ("decimal_value", models.DecimalField(blank=True, decimal_places=6, max_digits=18, null=True)),
            ("boolean_value", models.BooleanField(blank=True, null=True)),
            ("date_value", models.DateField(blank=True, null=True)),
            ("attribute_definition_revision", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="%(class)s_values", to="catalog.attributedefinitionrevision")),
            ("product_variant_revision", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="attribute_values", to="catalog.productvariantrevision")),
        ], options={"ordering": ("product_variant_revision_id", "attribute_definition_revision_id")}),
        migrations.CreateModel(name="AttributeValueChoice", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("choice_revision", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="attribute_value_selections", to="catalog.attributechoicerevision")),
            ("product_model_value", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="selected_choices", to="catalog.productmodelattributevalue")),
            ("product_value", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="selected_choices", to="catalog.productattributevalue")),
            ("product_variant_value", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="selected_choices", to="catalog.productvariantattributevalue")),
        ]),
        migrations.AddConstraint(model_name="productattributevalue", constraint=models.UniqueConstraint(fields=("product_revision", "attribute_definition_revision"), name="catalog_product_attr_value_uniq")),
        migrations.AddConstraint(model_name="productmodelattributevalue", constraint=models.UniqueConstraint(fields=("product_model_revision", "attribute_definition_revision"), name="catalog_model_attr_value_uniq")),
        migrations.AddConstraint(model_name="productvariantattributevalue", constraint=models.UniqueConstraint(fields=("product_variant_revision", "attribute_definition_revision"), name="catalog_variant_attr_value_uniq")),
        migrations.AddConstraint(model_name="attributevaluechoice", constraint=models.CheckConstraint(condition=(models.Q(product_value__isnull=False, product_model_value__isnull=True, product_variant_value__isnull=True) | models.Q(product_value__isnull=True, product_model_value__isnull=False, product_variant_value__isnull=True) | models.Q(product_value__isnull=True, product_model_value__isnull=True, product_variant_value__isnull=False)), name="catalog_attr_choice_exactly_one_owner")),
        migrations.AddConstraint(model_name="attributevaluechoice", constraint=models.UniqueConstraint(condition=models.Q(product_value__isnull=False), fields=("product_value", "choice_revision"), name="catalog_product_value_choice_uniq")),
        migrations.AddConstraint(model_name="attributevaluechoice", constraint=models.UniqueConstraint(condition=models.Q(product_model_value__isnull=False), fields=("product_model_value", "choice_revision"), name="catalog_model_value_choice_uniq")),
        migrations.AddConstraint(model_name="attributevaluechoice", constraint=models.UniqueConstraint(condition=models.Q(product_variant_value__isnull=False), fields=("product_variant_value", "choice_revision"), name="catalog_variant_value_choice_uniq")),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]
