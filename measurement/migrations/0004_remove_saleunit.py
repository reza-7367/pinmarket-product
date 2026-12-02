from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0045_productvariant_commerce_saleunit"),
        ("measurement", "0003_base_unit_transition_guard"),
    ]

    operations = [
        migrations.DeleteModel(
            name="SaleUnit",
        ),
    ]
