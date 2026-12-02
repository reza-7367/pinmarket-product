from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("catalog", "0044_legacy_attribute_value_trigger_table_safe_guards"),
        ("stores", "0016_store_coordinates_check_not_valid"),
    ]

    operations = [
        migrations.CreateModel(
            name="StoreProduct",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(blank=True, max_length=250)),
                ("description", models.TextField(blank=True)),
                ("sku", models.CharField(blank=True, max_length=100)),
                ("is_active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("product_variant", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="store_products", to="catalog.productvariant")),
                ("store", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="commerce_products", to="stores.store")),
            ],
            options={
                "ordering": ("store_id", "product_variant_id", "id"),
                "indexes": [
                    models.Index(fields=("store", "is_active"), name="commerce_store_product_active_idx"),
                    models.Index(fields=("product_variant", "is_active"), name="commerce_store_product_variant_idx"),
                ],
            },
        ),
        migrations.CreateModel(
            name="StoreOffer",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(blank=True, max_length=250)),
                ("price_toman", models.BigIntegerField()),
                ("availability", models.CharField(choices=[("ACTIVE", "قابل فروش"), ("INACTIVE", "غیرفعال"), ("RETIRED", "بازنشسته")], default="ACTIVE", max_length=12)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("store_product", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="offers", to="commerce.storeproduct")),
            ],
            options={
                "ordering": ("store_product_id", "id"),
                "indexes": [
                    models.Index(fields=("store_product", "availability"), name="commerce_offer_product_avail_idx"),
                ],
            },
        ),
        migrations.CreateModel(
            name="CommercialPackage",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=150)),
                ("conversion_factor", models.DecimalField(decimal_places=6, max_digits=18)),
                ("is_active", models.BooleanField(default=True)),
                ("store_offer", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="commercial_packages", to="commerce.storeoffer")),
                ("variant_package", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="commercial_packages", to="catalog.variantpackage")),
            ],
            options={"ordering": ("store_offer_id", "id")},
        ),
        migrations.CreateModel(
            name="Inventory",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("quantity", models.DecimalField(decimal_places=6, default=0, max_digits=18)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("store_product", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="inventory", to="commerce.storeproduct")),
            ],
        ),
        migrations.CreateModel(
            name="InventoryMovement",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("movement_type", models.CharField(choices=[("OPENING_BALANCE", "موجودی افتتاحیه"), ("SALE", "فروش"), ("RETURN", "مرجوعی"), ("ADJUSTMENT", "اصلاح")], max_length=20)),
                ("quantity_delta", models.DecimalField(decimal_places=6, max_digits=18)),
                ("source_type", models.CharField(max_length=80)),
                ("source_id", models.CharField(max_length=100)),
                ("idempotency_key", models.CharField(max_length=160, unique=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("inventory", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="movements", to="commerce.inventory")),
            ],
            options={
                "ordering": ("-created_at", "-id"),
                "indexes": [
                    models.Index(fields=("inventory", "created_at"), name="commerce_inventory_movement_inventory_time_idx"),
                    models.Index(fields=("source_type", "source_id"), name="commerce_inventory_movement_source_idx"),
                ],
            },
        ),
        migrations.AddConstraint(
            model_name="storeproduct",
            constraint=models.UniqueConstraint(fields=("store", "product_variant"), name="commerce_store_product_store_variant_uniq"),
        ),
        migrations.AddConstraint(
            model_name="storeoffer",
            constraint=models.CheckConstraint(condition=models.Q(("price_toman__gte", 0)), name="commerce_store_offer_price_toman_nonnegative"),
        ),
        migrations.AddConstraint(
            model_name="storeoffer",
            constraint=models.CheckConstraint(condition=models.Q(("availability__in", ["ACTIVE", "INACTIVE", "RETIRED"])), name="commerce_store_offer_availability_valid"),
        ),
        migrations.AddConstraint(
            model_name="commercialpackage",
            constraint=models.CheckConstraint(condition=models.Q(("conversion_factor__gt", 0)), name="commerce_package_conversion_positive"),
        ),
        migrations.AddConstraint(
            model_name="inventory",
            constraint=models.CheckConstraint(condition=models.Q(("quantity__gte", 0)), name="commerce_inventory_quantity_nonnegative"),
        ),
        migrations.AddConstraint(
            model_name="inventorymovement",
            constraint=models.CheckConstraint(condition=~models.Q(("quantity_delta", 0)), name="commerce_inventory_movement_delta_nonzero"),
        ),
    ]
