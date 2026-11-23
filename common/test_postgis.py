"""PostGIS واقعی در دسترس است و فاصله‌ی sphere آن با haversine پروژه هم‌خوان است."""
from django.db import connection
from django.test import TestCase, tag

from common.geo import haversine_km

PAIRS = [
    ((35.6892, 51.3890), (32.6546, 51.6680)),   # تهران ← اصفهان
    ((35.6892, 51.3890), (29.5918, 52.5837)),   # تهران ← شیراز
    ((35.7000, 51.4000), (35.7010, 51.4010)),   # چند ده متر
]
SQL = (
    "SELECT ST_Distance("
    "ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography,"
    "ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography, %s) / 1000.0"
)


def pg_km(a, b, spheroid):
    with connection.cursor() as cur:
        cur.execute(SQL, [a[1], a[0], b[1], b[0], spheroid])  # PostGIS: lng, lat
        return float(cur.fetchone()[0])


@tag('geo')
class PostgisAvailabilityTests(TestCase):
    def test_vendor_is_postgis_and_extension_present(self):
        self.assertEqual(connection.vendor, 'postgresql')
        with connection.cursor() as cur:
            cur.execute("SELECT PostGIS_Version()")
            self.assertTrue(cur.fetchone()[0])

    def test_sphere_distance_matches_haversine(self):
        for a, b in PAIRS:
            self.assertAlmostEqual(pg_km(a, b, False), haversine_km(*a, *b), delta=0.005)

    def test_spheroid_differs_from_haversine_by_less_than_half_percent(self):
        # اگر use_spheroid=true استفاده شود، مبلغ ارسال گردشده‌ی ۵۰۰ تومانی ممکن است جابه‌جا شود.
        a, b = PAIRS[0]
        diff = abs(pg_km(a, b, True) - haversine_km(*a, *b)) / haversine_km(*a, *b)
        self.assertLess(diff, 0.005)
