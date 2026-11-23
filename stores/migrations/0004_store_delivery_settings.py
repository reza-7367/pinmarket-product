from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('stores', '0003_alter_store_options'),
    ]

    operations = [
        migrations.AddField(
            model_name='store',
            name='delivery_radius_km',
            field=models.DecimalField(blank=True, decimal_places=1, max_digits=4, null=True, verbose_name='شعاع ارسال (کیلومتر)'),
        ),
        migrations.AddField(
            model_name='store',
            name='delivery_base_fee',
            field=models.DecimalField(decimal_places=0, default=0, max_digits=10, verbose_name='هزینه‌ی پایه‌ی ارسال (تومان)'),
        ),
        migrations.AddField(
            model_name='store',
            name='delivery_fee_per_km',
            field=models.DecimalField(decimal_places=0, default=0, max_digits=10, verbose_name='هزینه‌ی هر کیلومتر (تومان)'),
        ),
        migrations.AddField(
            model_name='store',
            name='free_delivery_threshold',
            field=models.DecimalField(blank=True, decimal_places=0, max_digits=10, null=True, verbose_name='ارسال رایگان برای خرید بالاتر از (تومان)'),
        ),
    ]
