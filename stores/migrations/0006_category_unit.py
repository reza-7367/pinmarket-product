from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('stores', '0005_store_second_shift'),
    ]

    operations = [
        migrations.AddField(
            model_name='category',
            name='unit',
            field=models.CharField(
                choices=[('عدد', 'عدد'), ('کیلوگرم', 'کیلوگرم'), ('گرم', 'گرم'), ('لیتر', 'لیتر'),
                         ('بسته', 'بسته'), ('جعبه', 'جعبه'), ('بطری', 'بطری'), ('متر', 'متر')],
                default='عدد', max_length=20, verbose_name='واحد',
            ),
        ),
    ]
