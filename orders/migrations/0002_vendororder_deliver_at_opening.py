from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('orders', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='vendororder',
            name='deliver_at_opening',
            field=models.BooleanField(default=False, verbose_name='ارسال در اولین ساعت کاری'),
        ),
    ]
