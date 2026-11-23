from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('orders', '0002_vendororder_deliver_at_opening'),
    ]

    operations = [
        migrations.AddField(
            model_name='order',
            name='latitude',
            field=models.DecimalField(blank=True, decimal_places=6, max_digits=9, null=True, verbose_name='عرض جغرافیایی تحویل'),
        ),
        migrations.AddField(
            model_name='order',
            name='longitude',
            field=models.DecimalField(blank=True, decimal_places=6, max_digits=9, null=True, verbose_name='طول جغرافیایی تحویل'),
        ),
        migrations.AddField(
            model_name='vendororder',
            name='delivery_fee',
            field=models.DecimalField(decimal_places=0, default=0, max_digits=10, verbose_name='هزینه‌ی ارسال'),
        ),
        migrations.AddField(
            model_name='vendororder',
            name='delivery_distance_km',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=6, null=True, verbose_name='فاصله‌ی تا مقصد (کیلومتر)'),
        ),
    ]
