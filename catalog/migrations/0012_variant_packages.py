import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0011_brand_integrity"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="PackageType",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.SlugField(max_length=40, unique=True)),
                ("name", models.CharField(max_length=100)),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="created_catalog_package_types", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ("code",), "verbose_name": "نوع بسته‌بندی", "verbose_name_plural": "انواع بسته‌بندی"},
        ),
        migrations.CreateModel(
            name="VariantPackage",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="created_catalog_variant_packages", to=settings.AUTH_USER_MODEL)),
                ("product_variant", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="packages", to="catalog.productvariant")),
            ],
            options={"ordering": ("product_variant_id", "id"), "verbose_name": "هویت بسته گونه محصول", "verbose_name_plural": "هویت بسته‌های گونه محصول"},
        ),
        migrations.CreateModel(
            name="VariantPackageRevision",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("revision_number", models.PositiveIntegerField()),
                ("status", models.CharField(choices=[("DRAFT", "پیش‌نویس"), ("PUBLISHED", "منتشرشده")], default="DRAFT", max_length=12)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                ("name", models.CharField(max_length=200)),
                ("packaging_level", models.CharField(choices=[("CONSUMER_UNIT", "واحد مصرف‌کننده"), ("INNER_PACK", "بسته داخلی"), ("CASE", "کارتن"), ("PALLET", "پالت")], max_length=20)),
                ("quantity", models.DecimalField(decimal_places=6, max_digits=18)),
                ("description", models.TextField(blank=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("published_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("package_type", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="package_revisions", to="catalog.packagetype")),
                ("product_variant_revision", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="package_revisions", to="catalog.productvariantrevision")),
                ("variant_package", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="revisions", to="catalog.variantpackage")),
            ],
            options={"ordering": ("variant_package_id", "revision_number"), "verbose_name": "نسخه بسته گونه محصول", "verbose_name_plural": "نسخه‌های بسته گونه محصول"},
        ),
        migrations.AddField(
            model_name="variantpackage", name="current_published_revision",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.variantpackagerevision"),
        ),
        migrations.AddConstraint(model_name="variantpackagerevision", constraint=models.UniqueConstraint(fields=("variant_package", "revision_number"), name="catalog_variant_package_revision_uniq")),
        migrations.AddConstraint(model_name="variantpackagerevision", constraint=models.CheckConstraint(condition=Q(revision_number__gt=0), name="catalog_variant_package_revision_positive")),
        migrations.AddConstraint(model_name="variantpackagerevision", constraint=models.CheckConstraint(condition=Q(status="DRAFT", published_at__isnull=True) | Q(status="PUBLISHED", published_at__isnull=False), name="catalog_variant_package_revision_timestamp")),
        migrations.AddConstraint(model_name="variantpackagerevision", constraint=models.CheckConstraint(condition=Q(quantity__gt=0), name="catalog_variant_package_quantity_positive")),
        migrations.AddConstraint(model_name="variantpackagerevision", constraint=models.CheckConstraint(condition=Q(packaging_level__in=["CONSUMER_UNIT", "INNER_PACK", "CASE", "PALLET"]), name="catalog_variant_package_level_valid")),
    ]
