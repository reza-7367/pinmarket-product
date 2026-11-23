from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('orders', '0004_address_title_status_log'),
    ]

    operations = [
        migrations.AddField(
            model_name='vendororder',
            name='cancel_reason',
            field=models.CharField(blank=True, default='', max_length=300, verbose_name='علت لغو'),
        ),
    ]
