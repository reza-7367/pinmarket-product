from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('stores', '0004_store_delivery_settings'),
    ]

    operations = [
        migrations.AddField(
            model_name='store',
            name='opening_time2',
            field=models.TimeField(blank=True, null=True, verbose_name='ساعت بازگشایی شیفت دوم'),
        ),
        migrations.AddField(
            model_name='store',
            name='closing_time2',
            field=models.TimeField(blank=True, null=True, verbose_name='ساعت بسته شدن شیفت دوم'),
        ),
    ]
