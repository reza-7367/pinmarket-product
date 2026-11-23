from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0039_product_category_transfer_aggregate"),
    ]

    operations = [
        migrations.RenameIndex(
            model_name="productcategoryassignment",
            old_name="catalog_prod_cat_assign_time_idx",
            new_name="cat_prod_cat_assign_time_idx",
        ),
    ]
