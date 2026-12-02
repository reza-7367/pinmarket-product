from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0044_legacy_attribute_value_trigger_table_safe_guards"),
        ("commerce", "0002_saleunit"),
    ]

    operations = [
        migrations.AlterField(
            model_name="productvariant",
            name="sale_unit",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="catalog_variants",
                to="commerce.saleunit",
            ),
        ),
    ]
