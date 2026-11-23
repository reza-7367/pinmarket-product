"""انتخاب مکانی فروشگاه‌ها با PostGIS (فقط «انتخاب»؛ فاصله‌ی نمایشی و هزینه‌ی ارسال با haversine می‌ماند)."""
from django.contrib.gis.db.models.functions import Distance
from django.contrib.gis.geos import Point
from django.contrib.gis.measure import D
from django.db.models import FloatField
from django.db.models.expressions import RawSQL

# PostGIS (geography) به‌طور پیش‌فرض spheroid اندازه می‌گیرد و تا ~۰٫۳٪ با haversine فرق دارد.
# پیش‌فیلتر شعاع را کمی گشاد می‌گیریم تا هیچ فروشگاهی که haversine داخل شعاع می‌داند حذف نشود؛
# فیلتر دقیق شعاع بعداً در rank_stores با haversine انجام می‌شود.
RADIUS_PREFILTER_FACTOR = 1.01
RADIUS_PREFILTER_PAD_KM = 0.05


def nearest_stores(queryset, lat, lng, radius_km=None, limit=300):
    """
    queryset فروشگاه‌ها را به «نزدیک‌ترین limit فروشگاه» به (lat, lng) محدود می‌کند
    (queryset برش‌خورده؛ ترتیب: فاصله، سپس id برای پایداری).
    فروشگاه‌های بدون location حذف می‌شوند. مرتب‌سازی نهایی بازبودن/فاصله در rank_stores است.

    توجه (DM-083): وقتی بیش از limit فروشگاه واجد شرایط باشد، «نزدیک‌ترین limit تا» انتخاب می‌شوند
    و بعد مرتب می‌شوند؛ یعنی فروشگاه بازِ دورتر از رتبه‌ی limit دیگر دیده نمی‌شود. برای ≤ limit فروشگاه
    خروجی با مسیر قبلی (مرتب‌سازی همه، بعد برش) یکی است.
    """
    point = Point(float(lng), float(lat), srid=4326)
    queryset = queryset.filter(location__isnull=False)
    if radius_km:
        padded = float(radius_km) * RADIUS_PREFILTER_FACTOR + RADIUS_PREFILTER_PAD_KM
        queryset = queryset.filter(location__dwithin=(point, D(km=padded)))
    if radius_km:
        # شعاع داده شده: ایندکس با dwithin فیلتر می‌کند و مجموعه‌ی کوچک است
        return queryset.annotate(pg_distance=Distance('location', point)).order_by('pg_distance', 'id')[:limit]
    # بدون شعاع: مرتب‌سازی KNN (عملگر <->) از روی ایندکس GiST؛ بدون آن همه‌ی ردیف‌ها Seq Scan + Sort می‌شدند.
    # id برای ترتیب پایدار فروشگاه‌های هم‌مختصات؛ Incremental Sort روی همان گروه‌های هم‌فاصله اجرا می‌شود.
    table = queryset.model._meta.db_table
    knn = RawSQL(
        f'"{table}"."location" <-> ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography',
        [float(lng), float(lat)], output_field=FloatField(),
    )
    return queryset.order_by(knn, 'id')[:limit]
