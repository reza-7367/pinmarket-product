"""گزارش فقط‌خواندنی مختصات ناقص/خارج از بازه (DM-090) — قبل از اجرای stores.0015 / accounts.0004.

هیچ رکوردی تغییر یا حذف نمی‌شود. فقط ستون‌های latitude/longitude (که قبل از مایگریشن هم وجودارند)
خوانده می‌شوند؛ پس روی دیتابیس بدون ستون location هم کار می‌کند.
رکوردهای ناقص/خارج از بازه پس از مایگریشن location=NULL می‌گیرند و Decimalهای اصلی دست‌نخورده می‌مانند.
"""
from django.apps import apps
from django.core.management.base import BaseCommand
from django.db.models import Q

from common.spatial import LATITUDE_RANGE, LONGITUDE_RANGE

TARGETS = ('stores.Store', 'accounts.UserAddress')


def classify_queries():
    lat_null, lng_null = Q(latitude__isnull=True), Q(longitude__isnull=True)
    incomplete = (lat_null & ~lng_null) | (~lat_null & lng_null)
    # NaN در numeric پستگرس از همهٔ مقادیر بزرگ‌تر است؛ پس با __gt در «خارج از بازه» می‌افتد.
    out_of_range = (
        Q(latitude__lt=LATITUDE_RANGE[0]) | Q(latitude__gt=LATITUDE_RANGE[1])
        | Q(longitude__lt=LONGITUDE_RANGE[0]) | Q(longitude__gt=LONGITUDE_RANGE[1])
    )
    zero_zero = Q(latitude=0, longitude=0)
    return {'incomplete': incomplete, 'out_of_range': out_of_range, 'zero_zero': zero_zero}


class Command(BaseCommand):
    help = 'گزارش فقط‌خواندنی مختصات ناقص و خارج از بازه (شمار + نمونه) بدون هیچ تغییری.'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=20, help='حداکثر نمونه برای هر جدول/دسته')
        parser.add_argument('--fail-on-invalid', action='store_true',
                            help='اگر رکورد ناقص/خارج از بازه بود با کد خروج ۱ تمام شود')

    def handle(self, *args, limit=20, fail_on_invalid=False, **options):
        total_invalid = 0
        for label in TARGETS:
            model = apps.get_model(label)
            table = model._meta.db_table
            qs = model._default_manager.all()
            self.stdout.write(f'== {table}  (کل ردیف‌ها: {qs.count()})')
            for kind, cond in classify_queries().items():
                matched = qs.filter(cond)
                count = matched.count()
                note = ' (نقطهٔ معتبر؛ فقط اطلاع‌رسانی)' if kind == 'zero_zero' else ' → location=NULL'
                self.stdout.write(f'  {kind}: {count}{note}')
                if kind != 'zero_zero':
                    total_invalid += count
                for pk, lat, lng in matched.order_by('pk').values_list('pk', 'latitude', 'longitude')[:limit]:
                    self.stdout.write(f'    id={pk} latitude={lat} longitude={lng}')
        self.stdout.write(f'مجموع ردیف‌های ناقص/خارج از بازه (با احتساب تکرار بین دسته‌ها): {total_invalid}')
        if fail_on_invalid and total_invalid:
            raise SystemExit(1)
