from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion

def pin_attribute_definition_revisions(apps, schema_editor):
    CategoryAttribute = apps.get_model('catalog', 'CategoryAttribute')
    AttributeDefinition = apps.get_model('catalog', 'AttributeDefinition')
    alias = schema_editor.connection.alias
    for row in CategoryAttribute.objects.using(alias).all().iterator():
        revision_id = AttributeDefinition.objects.using(alias).filter(pk=row.attribute_definition_id).values_list('current_published_revision_id', flat=True).first()
        if revision_id is None:
            raise RuntimeError('CategoryAttribute has no published AttributeDefinition revision.')
        row.attribute_definition_revision_id = revision_id
        row.save(update_fields=('attribute_definition_revision',))

FORWARD_SQL = r'''
CREATE OR REPLACE FUNCTION catalog_attribute_choice_guard_fn() RETURNS trigger AS $$
DECLARE dtype varchar(20);
BEGIN
  SELECT data_type INTO dtype FROM catalog_attributedefinition WHERE id=NEW.attribute_definition_id;
  IF dtype NOT IN ('SINGLE_CHOICE','MULTIPLE_CHOICE') THEN RAISE EXCEPTION 'AttributeChoice requires a choice definition'; END IF;
  IF TG_OP='UPDATE' AND (NEW.attribute_definition_id<>OLD.attribute_definition_id OR NEW.code<>OLD.code) THEN RAISE EXCEPTION 'AttributeChoice identity is immutable'; END IF;
  RETURN NEW;
END; $$ LANGUAGE plpgsql;
CREATE TRIGGER catalog_attribute_choice_guard BEFORE INSERT OR UPDATE ON catalog_attributechoice FOR EACH ROW EXECUTE FUNCTION catalog_attribute_choice_guard_fn();

CREATE OR REPLACE FUNCTION catalog_attribute_choice_revision_guard_fn() RETURNS trigger AS $$
DECLARE dtype varchar(20);
BEGIN
  SELECT d.data_type INTO dtype FROM catalog_attributechoice c JOIN catalog_attributedefinition d ON d.id=c.attribute_definition_id WHERE c.id=NEW.attribute_choice_id;
  IF dtype NOT IN ('SINGLE_CHOICE','MULTIPLE_CHOICE') THEN RAISE EXCEPTION 'AttributeChoiceRevision requires a choice definition'; END IF;
  IF TG_OP='UPDATE' AND NEW.attribute_choice_id<>OLD.attribute_choice_id THEN RAISE EXCEPTION 'AttributeChoiceRevision owner is immutable'; END IF;
  IF TG_OP='UPDATE' AND OLD.status='PUBLISHED' THEN RAISE EXCEPTION 'Published Catalog revisions are immutable'; END IF;
  RETURN NEW;
END; $$ LANGUAGE plpgsql;
CREATE TRIGGER catalog_attribute_choice_revision_guard BEFORE INSERT OR UPDATE ON catalog_attributechoicerevision FOR EACH ROW EXECUTE FUNCTION catalog_attribute_choice_revision_guard_fn();

CREATE OR REPLACE FUNCTION catalog_attribute_choice_revision_delete_guard_fn() RETURNS trigger AS $$
BEGIN
  IF OLD.status='PUBLISHED' THEN RAISE EXCEPTION 'Published Catalog revisions are immutable'; END IF;
  RETURN OLD;
END; $$ LANGUAGE plpgsql;
CREATE TRIGGER catalog_attribute_choice_revision_delete_guard BEFORE DELETE ON catalog_attributechoicerevision FOR EACH ROW EXECUTE FUNCTION catalog_attribute_choice_revision_delete_guard_fn();

CREATE OR REPLACE FUNCTION catalog_attribute_choice_pointer_guard_fn() RETURNS trigger AS $$
DECLARE owner_id bigint; st varchar(12);
BEGIN
  IF NEW.current_published_revision_id IS NOT NULL THEN
    SELECT attribute_choice_id,status INTO owner_id,st FROM catalog_attributechoicerevision WHERE id=NEW.current_published_revision_id;
    IF owner_id IS DISTINCT FROM NEW.id OR st IS DISTINCT FROM 'PUBLISHED' THEN RAISE EXCEPTION 'AttributeChoice pointer must reference its own published revision'; END IF;
  END IF;
  RETURN NEW;
END; $$ LANGUAGE plpgsql;
CREATE TRIGGER catalog_attribute_choice_pointer_guard BEFORE INSERT OR UPDATE OF current_published_revision_id ON catalog_attributechoice FOR EACH ROW EXECUTE FUNCTION catalog_attribute_choice_pointer_guard_fn();

CREATE OR REPLACE FUNCTION catalog_category_attribute_choice_guard_fn() RETURNS trigger AS $$
DECLARE cstatus varchar(12); did bigint; cdid bigint; rstatus varchar(12); active boolean; mode varchar(12);
BEGIN
  IF TG_OP='DELETE' THEN
    SELECT cr.status INTO cstatus FROM catalog_categoryattribute ca JOIN catalog_categoryrevision cr ON cr.id=ca.category_revision_id WHERE ca.id=OLD.category_attribute_id;
    IF cstatus='PUBLISHED' THEN RAISE EXCEPTION 'Published CategoryRevision choice configuration is immutable'; END IF;
    RETURN OLD;
  END IF;
  IF TG_OP='UPDATE' AND (NEW.category_attribute_id<>OLD.category_attribute_id OR NEW.choice_revision_id<>OLD.choice_revision_id) THEN RAISE EXCEPTION 'CategoryAttributeChoice ownership is immutable'; END IF;
  SELECT ca.attribute_definition_id,ca.allowed_choice_mode,cr.status INTO did,mode,cstatus FROM catalog_categoryattribute ca JOIN catalog_categoryrevision cr ON cr.id=ca.category_revision_id WHERE ca.id=NEW.category_attribute_id;
  SELECT c.attribute_definition_id,r.status,r.is_active INTO cdid,rstatus,active FROM catalog_attributechoicerevision r JOIN catalog_attributechoice c ON c.id=r.attribute_choice_id WHERE r.id=NEW.choice_revision_id;
  IF cstatus IS DISTINCT FROM 'DRAFT' OR mode IS DISTINCT FROM 'RESTRICTED' OR cdid IS DISTINCT FROM did OR rstatus IS DISTINCT FROM 'PUBLISHED' OR active IS DISTINCT FROM true THEN RAISE EXCEPTION 'Invalid CategoryAttributeChoice'; END IF;
  RETURN NEW;
END; $$ LANGUAGE plpgsql;
CREATE TRIGGER catalog_category_attribute_choice_guard BEFORE INSERT OR UPDATE OR DELETE ON catalog_categoryattributechoice FOR EACH ROW EXECUTE FUNCTION catalog_category_attribute_choice_guard_fn();

CREATE OR REPLACE FUNCTION catalog_category_attribute_revision_guard_fn() RETURNS trigger AS $$
DECLARE pinned_id bigint; pinned_status varchar(12);
BEGIN
  IF TG_OP='DELETE' THEN
    IF EXISTS(SELECT 1 FROM catalog_categoryrevision WHERE id=OLD.category_revision_id AND status='PUBLISHED') THEN RAISE EXCEPTION 'Published CategoryRevision attribute configuration is immutable'; END IF;
    RETURN OLD;
  END IF;
  IF TG_OP='UPDATE' AND (NEW.category_revision_id<>OLD.category_revision_id OR NEW.attribute_definition_id<>OLD.attribute_definition_id) THEN RAISE EXCEPTION 'CategoryAttribute ownership is immutable'; END IF;
  SELECT attribute_definition_id,status INTO pinned_id,pinned_status FROM catalog_attributedefinitionrevision WHERE id=NEW.attribute_definition_revision_id;
  IF pinned_id IS DISTINCT FROM NEW.attribute_definition_id OR pinned_status IS DISTINCT FROM 'PUBLISHED' THEN RAISE EXCEPTION 'CategoryAttribute must pin its own published AttributeDefinitionRevision'; END IF;
  IF NOT EXISTS(SELECT 1 FROM catalog_categoryrevision WHERE id=NEW.category_revision_id AND status='DRAFT') THEN RAISE EXCEPTION 'CategoryAttribute can only change on draft CategoryRevision'; END IF;
  RETURN NEW;
END; $$ LANGUAGE plpgsql;
CREATE TRIGGER catalog_category_attribute_revision_guard BEFORE INSERT OR UPDATE OR DELETE ON catalog_categoryattribute FOR EACH ROW EXECUTE FUNCTION catalog_category_attribute_revision_guard_fn();
'''

REVERSE_SQL = r'''
DROP TRIGGER IF EXISTS catalog_category_attribute_revision_guard ON catalog_categoryattribute;
DROP FUNCTION IF EXISTS catalog_category_attribute_revision_guard_fn();
DROP TRIGGER IF EXISTS catalog_category_attribute_choice_guard ON catalog_categoryattributechoice;
DROP FUNCTION IF EXISTS catalog_category_attribute_choice_guard_fn();
DROP TRIGGER IF EXISTS catalog_attribute_choice_pointer_guard ON catalog_attributechoice;
DROP FUNCTION IF EXISTS catalog_attribute_choice_pointer_guard_fn();
DROP TRIGGER IF EXISTS catalog_attribute_choice_revision_delete_guard ON catalog_attributechoicerevision;
DROP FUNCTION IF EXISTS catalog_attribute_choice_revision_delete_guard_fn();
DROP TRIGGER IF EXISTS catalog_attribute_choice_revision_guard ON catalog_attributechoicerevision;
DROP FUNCTION IF EXISTS catalog_attribute_choice_revision_guard_fn();
DROP TRIGGER IF EXISTS catalog_attribute_choice_guard ON catalog_attributechoice;
DROP FUNCTION IF EXISTS catalog_attribute_choice_guard_fn();
'''

class Migration(migrations.Migration):
    dependencies = [
        ('catalog', '0005_category_attribute_required_enabled'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name='AttributeChoice',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('code', models.SlugField(max_length=80)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('created_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='created_catalog_attribute_choices', to=settings.AUTH_USER_MODEL)),
                ('attribute_definition', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='choices', to='catalog.attributedefinition')),
            ],
        ),
        migrations.CreateModel(
            name='AttributeChoiceRevision',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('revision_number', models.PositiveIntegerField()),
                ('status', models.CharField(choices=[('DRAFT','پیش‌نویس'),('PUBLISHED','منتشرشده')], default='DRAFT', max_length=12)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('created_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('published_at', models.DateTimeField(blank=True, null=True)),
                ('published_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('label', models.CharField(max_length=150)),
                ('description', models.TextField(blank=True)),
                ('is_active', models.BooleanField(default=True)),
                ('attribute_choice', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='revisions', to='catalog.attributechoice')),
            ],
        ),
        migrations.AddField(model_name='attributechoice', name='current_published_revision', field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='catalog.attributechoicerevision')),
        migrations.AddField(model_name='categoryattribute', name='attribute_definition_revision', field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='category_configurations', to='catalog.attributedefinitionrevision')),
        migrations.AddField(model_name='categoryattribute', name='allowed_choice_mode', field=models.CharField(choices=[('ALL','همه گزینه‌های فعال'),('RESTRICTED','مجموعه محدود')], default='ALL', max_length=12)),
        migrations.RunPython(pin_attribute_definition_revisions, migrations.RunPython.noop),
        migrations.AlterField(model_name='categoryattribute', name='attribute_definition_revision', field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='category_configurations', to='catalog.attributedefinitionrevision')),
        migrations.CreateModel(name='CategoryAttributeChoice', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('category_attribute', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='allowed_choices', to='catalog.categoryattribute')),
            ('choice_revision', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='category_configurations', to='catalog.attributechoicerevision')),
        ]),
        migrations.AddConstraint(model_name='attributechoice', constraint=models.UniqueConstraint(fields=('attribute_definition','code'), name='catalog_attribute_choice_code_uniq')),
        migrations.AddConstraint(model_name='attributechoicerevision', constraint=models.UniqueConstraint(fields=('attribute_choice','revision_number'), name='catalog_attribute_choice_revision_uniq')),
        migrations.AddConstraint(model_name='attributechoicerevision', constraint=models.CheckConstraint(condition=models.Q(revision_number__gt=0), name='catalog_attribute_choice_revision_positive')),
        migrations.AddConstraint(model_name='attributechoicerevision', constraint=models.CheckConstraint(condition=(models.Q(status='DRAFT', published_at__isnull=True) | models.Q(status='PUBLISHED', published_at__isnull=False)), name='catalog_attribute_choice_revision_timestamp')),
        migrations.AddConstraint(model_name='categoryattributechoice', constraint=models.UniqueConstraint(fields=('category_attribute','choice_revision'), name='catalog_category_attribute_choice_uniq')),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]