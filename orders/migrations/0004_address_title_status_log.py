import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('orders', '0003_delivery_fields'),
    ]

    operations = [
        migrations.AddField(
            model_name='order',
            name='address_title',
            field=models.CharField(blank=True, default='', max_length=30, verbose_name='عنوان آدرس'),
        ),
        migrations.CreateModel(
            name='VendorOrderStatusLog',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('from_status', models.CharField(max_length=20, verbose_name='از وضعیت')),
                ('to_status', models.CharField(max_length=20, verbose_name='به وضعیت')),
                ('created', models.DateTimeField(auto_now_add=True, verbose_name='زمان')),
                ('changed_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL, verbose_name='تغییر داده توسط')),
                ('vendor_order', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='status_logs', to='orders.vendororder', verbose_name='مرسوله')),
            ],
            options={
                'verbose_name': 'تاریخچه\u200cی وضعیت مرسوله',
                'verbose_name_plural': 'تاریخچه\u200cی وضعیت مرسوله\u200cها',
                'ordering': ['created', 'id'],
            },
        ),
    ]
