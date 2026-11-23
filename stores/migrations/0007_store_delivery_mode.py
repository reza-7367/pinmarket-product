from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('stores', '0006_category_unit'),
    ]

    operations = [
        migrations.AddField(
            model_name='store',
            name='delivery_mode',
            field=models.CharField(
                choices=[('free', 'ارسال رایگان برای همه‌ی سفارش‌ها'), ('paid', 'ارسال با هزینه (پیک)')],
                default='free', max_length=10, verbose_name='نوع ارسال',
            ),
        ),
    ]
