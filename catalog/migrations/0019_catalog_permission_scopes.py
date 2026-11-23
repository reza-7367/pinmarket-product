from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def seed_catalog_permissions(apps, schema_editor):
    Permission = apps.get_model("catalog", "CatalogPermission")
    RolePermission = apps.get_model("catalog", "CatalogRolePermission")
    permissions = [
        ("catalog.view", "مشاهده کاتالوگ"),
        ("catalog.edit_draft", "ویرایش پیش‌نویس"),
        ("catalog.submit_review", "ارسال برای بازبینی"),
        ("catalog.review", "بازبینی"),
        ("catalog.approve", "تأیید"),
        ("catalog.publish", "انتشار"),
        ("catalog.merge_request", "درخواست ادغام"),
        ("catalog.merge_execute", "اجرای ادغام"),
        ("catalog.recover", "بازیابی"),
        ("catalog.retire", "بازنشسته‌سازی"),
        ("catalog.media_manage", "مدیریت رسانه کاتالوگ"),
        ("catalog.permission_manage", "مدیریت مجوزها"),
        ("catalog.audit_read", "مشاهده سوابق ممیزی"),
    ]
    permission_rows = {}
    for code, label in permissions:
        permission_rows[code], _ = Permission.objects.get_or_create(
            code=code, defaults={"label": label, "description": ""}
        )
    bundles = {
        "CATALOG_VIEWER": ("catalog.view",),
        "CATALOG_EDITOR": ("catalog.view", "catalog.edit_draft", "catalog.submit_review"),
        "CATALOG_REVIEWER": ("catalog.view", "catalog.review", "catalog.approve"),
        "CATALOG_ADMIN": tuple(code for code, _ in permissions),
    }
    for role, codes in bundles.items():
        for code in codes:
            RolePermission.objects.get_or_create(role=role, permission_id=permission_rows[code].pk)


def unseed_catalog_permissions(apps, schema_editor):
    RolePermission = apps.get_model("catalog", "CatalogRolePermission")
    Permission = apps.get_model("catalog", "CatalogPermission")
    RolePermission.objects.all().delete()
    Permission.objects.filter(code__startswith="catalog.").delete()


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0018_measurement_revision_pins"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="CatalogPermission",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.CharField(max_length=64, unique=True)),
                ("label", models.CharField(max_length=120)),
                ("description", models.TextField(blank=True)),
            ],
            options={"ordering": ("code",)},
        ),
        migrations.CreateModel(
            name="CatalogScope",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("scope_type", models.CharField(choices=[("GLOBAL", "سراسری"), ("CATEGORY", "دسته‌بندی"), ("ENTITY", "هویت مشخص")], max_length=12)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("attribute_choice", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.attributechoice")),
                ("attribute_definition", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.attributedefinition")),
                ("brand", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.brand")),
                ("category", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.category")),
                ("product", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.product")),
                ("product_model", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.productmodel")),
                ("product_variant", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.productvariant")),
                ("variant_package", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.variantpackage")),
            ],
            options={"ordering": ("scope_type", "id")},
        ),
        migrations.CreateModel(
            name="CatalogRolePermission",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("role", models.CharField(choices=[("CATALOG_ADMIN", "مدیر کاتالوگ"), ("CATALOG_EDITOR", "ویرایشگر کاتالوگ"), ("CATALOG_REVIEWER", "بازبین کاتالوگ"), ("CATALOG_VIEWER", "مشاهده‌گر کاتالوگ")], max_length=24)),
                ("permission", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="role_bindings", to="catalog.catalogpermission")),
            ],
            options={"ordering": ("role", "permission__code")},
        ),
        migrations.CreateModel(
            name="CatalogRoleAssignment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("role", models.CharField(choices=[("CATALOG_ADMIN", "مدیر کاتالوگ"), ("CATALOG_EDITOR", "ویرایشگر کاتالوگ"), ("CATALOG_REVIEWER", "بازبین کاتالوگ"), ("CATALOG_VIEWER", "مشاهده‌گر کاتالوگ")], max_length=24)),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("revoked_at", models.DateTimeField(blank=True, null=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="created_catalog_role_assignments", to=settings.AUTH_USER_MODEL)),
                ("revoked_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="revoked_catalog_role_assignments", to=settings.AUTH_USER_MODEL)),
                ("scope", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="assignments", to="catalog.catalogscope")),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="catalog_role_assignments", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ("user_id", "role", "scope_id")},
        ),
        migrations.AddConstraint(
            model_name="catalogscope",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(scope_type="GLOBAL", category__isnull=True, product__isnull=True, product_model__isnull=True, product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=True, brand__isnull=True, variant_package__isnull=True)
                    | models.Q(scope_type="CATEGORY", category__isnull=False, product__isnull=True, product_model__isnull=True, product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=True, brand__isnull=True, variant_package__isnull=True)
                    | models.Q(scope_type="ENTITY", category__isnull=False, product__isnull=True, product_model__isnull=True, product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=True, brand__isnull=True, variant_package__isnull=True)
                    | models.Q(scope_type="ENTITY", category__isnull=True, product__isnull=False, product_model__isnull=True, product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=True, brand__isnull=True, variant_package__isnull=True)
                    | models.Q(scope_type="ENTITY", category__isnull=True, product__isnull=True, product_model__isnull=False, product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=True, brand__isnull=True, variant_package__isnull=True)
                    | models.Q(scope_type="ENTITY", category__isnull=True, product__isnull=True, product_model__isnull=True, product_variant__isnull=False, attribute_definition__isnull=True, attribute_choice__isnull=True, brand__isnull=True, variant_package__isnull=True)
                    | models.Q(scope_type="ENTITY", category__isnull=True, product__isnull=True, product_model__isnull=True, product_variant__isnull=True, attribute_definition__isnull=False, attribute_choice__isnull=True, brand__isnull=True, variant_package__isnull=True)
                    | models.Q(scope_type="ENTITY", category__isnull=True, product__isnull=True, product_model__isnull=True, product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=False, brand__isnull=True, variant_package__isnull=True)
                    | models.Q(scope_type="ENTITY", category__isnull=True, product__isnull=True, product_model__isnull=True, product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=True, brand__isnull=False, variant_package__isnull=True)
                    | models.Q(scope_type="ENTITY", category__isnull=True, product__isnull=True, product_model__isnull=True, product_variant__isnull=True, attribute_definition__isnull=True, attribute_choice__isnull=True, brand__isnull=True, variant_package__isnull=False)
                ),
                name="catalog_scope_shape_valid",
            ),
        ),
        migrations.AddConstraint(model_name="catalogscope", constraint=models.UniqueConstraint(condition=models.Q(scope_type="GLOBAL"), fields=("scope_type",), name="catalog_global_scope_uniq")),
        migrations.AddConstraint(model_name="catalogscope", constraint=models.UniqueConstraint(condition=models.Q(category__isnull=False), fields=("scope_type", "category"), name="catalog_category_scope_uniq")),
        migrations.AddConstraint(model_name="catalogscope", constraint=models.UniqueConstraint(condition=models.Q(product__isnull=False), fields=("scope_type", "product"), name="catalog_product_scope_uniq")),
        migrations.AddConstraint(model_name="catalogscope", constraint=models.UniqueConstraint(condition=models.Q(product_model__isnull=False), fields=("scope_type", "product_model"), name="catalog_product_model_scope_uniq")),
        migrations.AddConstraint(model_name="catalogscope", constraint=models.UniqueConstraint(condition=models.Q(product_variant__isnull=False), fields=("scope_type", "product_variant"), name="catalog_product_variant_scope_uniq")),
        migrations.AddConstraint(model_name="catalogscope", constraint=models.UniqueConstraint(condition=models.Q(attribute_definition__isnull=False), fields=("scope_type", "attribute_definition"), name="catalog_attribute_scope_uniq")),
        migrations.AddConstraint(model_name="catalogscope", constraint=models.UniqueConstraint(condition=models.Q(attribute_choice__isnull=False), fields=("scope_type", "attribute_choice"), name="catalog_attribute_choice_scope_uniq")),
        migrations.AddConstraint(model_name="catalogscope", constraint=models.UniqueConstraint(condition=models.Q(brand__isnull=False), fields=("scope_type", "brand"), name="catalog_brand_scope_uniq")),
        migrations.AddConstraint(model_name="catalogscope", constraint=models.UniqueConstraint(condition=models.Q(variant_package__isnull=False), fields=("scope_type", "variant_package"), name="catalog_variant_package_scope_uniq")),
        migrations.AddConstraint(model_name="catalogrolepermission", constraint=models.UniqueConstraint(fields=("role", "permission"), name="catalog_role_permission_uniq")),
        migrations.AddConstraint(model_name="catalogrolepermission", constraint=models.CheckConstraint(condition=models.Q(role__in=["CATALOG_ADMIN", "CATALOG_EDITOR", "CATALOG_REVIEWER", "CATALOG_VIEWER"]), name="catalog_role_permission_role_valid")),
        migrations.AddConstraint(model_name="catalogroleassignment", constraint=models.UniqueConstraint(condition=models.Q(is_active=True), fields=("user", "role", "scope"), name="catalog_user_role_scope_uniq")),
        migrations.AddConstraint(model_name="catalogroleassignment", constraint=models.CheckConstraint(condition=(models.Q(is_active=True, revoked_at__isnull=True, revoked_by__isnull=True) | models.Q(is_active=False, revoked_at__isnull=False)), name="catalog_role_assignment_revocation_consistent")),
        migrations.AddConstraint(model_name="catalogroleassignment", constraint=models.CheckConstraint(condition=models.Q(role__in=["CATALOG_ADMIN", "CATALOG_EDITOR", "CATALOG_REVIEWER", "CATALOG_VIEWER"]), name="catalog_role_assignment_role_valid")),
        migrations.RunPython(seed_catalog_permissions, unseed_catalog_permissions),
    ]
