import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0009_attribute_value_integrity"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Brand",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="created_catalog_brands", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ("id",), "verbose_name": "هویت برند", "verbose_name_plural": "هویت برندها"},
        ),
        migrations.CreateModel(
            name="BrandRevision",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("revision_number", models.PositiveIntegerField()),
                ("status", models.CharField(choices=[("DRAFT", "پیش‌نویس"), ("PUBLISHED", "منتشرشده")], default="DRAFT", max_length=12)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                ("canonical_name", models.CharField(max_length=200)),
                ("description", models.TextField(blank=True)),
                ("website_url", models.URLField(blank=True, max_length=500)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("published_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("brand", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="revisions", to="catalog.brand")),
            ],
            options={"ordering": ("brand_id", "revision_number"), "verbose_name": "نسخه برند", "verbose_name_plural": "نسخه‌های برند"},
        ),
        migrations.AddField(
            model_name="brand",
            name="current_published_revision",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.brandrevision"),
        ),
        migrations.AddConstraint(model_name="brandrevision", constraint=models.UniqueConstraint(fields=("brand", "revision_number"), name="catalog_brand_revision_number_uniq")),
        migrations.AddConstraint(model_name="brandrevision", constraint=models.CheckConstraint(condition=Q(revision_number__gt=0), name="catalog_brand_revision_number_positive")),
        migrations.AddConstraint(model_name="brandrevision", constraint=models.CheckConstraint(condition=Q(status="DRAFT", published_at__isnull=True) | Q(status="PUBLISHED", published_at__isnull=False), name="catalog_brand_revision_timestamp")),
        migrations.CreateModel(
            name="BrandAlias",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("namespace", models.CharField(default="GLOBAL", max_length=32)),
                ("alias", models.CharField(max_length=200)),
                ("normalized_alias", models.CharField(editable=False, max_length=200)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="created_catalog_brand_aliases", to=settings.AUTH_USER_MODEL)),
                ("brand", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="aliases", to="catalog.brand")),
            ],
            options={"ordering": ("namespace", "normalized_alias", "id"), "verbose_name": "نام مستعار برند", "verbose_name_plural": "نام‌های مستعار برند"},
        ),
        migrations.AddConstraint(model_name="brandalias", constraint=models.UniqueConstraint(fields=("namespace", "normalized_alias"), name="catalog_brand_alias_namespace_value_uniq")),
    ]
