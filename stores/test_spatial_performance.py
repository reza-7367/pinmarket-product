"""بررسی مقیاس: ۳۰٬۰۰۰ فروشگاه ساختگی (seed ثابت) روی PostGIS واقعی؛ درستی + استفاده از ایندکس + کوئری محدود."""
import random
import time
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.gis.geos import Point
from django.db import connection
from django.test import TestCase, tag
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from common.geo import haversine_km

from .models import Store, Vendor
from .spatial import nearest_stores

User = get_user_model()
N = 30_000
CENTER = (35.70, 51.40)


@tag('geo', 'perf')
class SpatialScaleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user = User.objects.create_user(mobile='+989121234567', password='x')
        vendor = Vendor.objects.create(user=user, name='v')
        rng = random.Random(42)
        cls.coords = {}
        batch = []
        for i in range(N):
            lat, lng = round(rng.uniform(25.0, 39.5), 6), round(rng.uniform(44.0, 63.5), 6)
            batch.append(Store(
                vendor=vendor, name=f'p{i}', slug=f'perf-{i}', neighborhood='m', address='a',
                phone_number='09121234567', is_active=True,
                latitude=Decimal(str(lat)), longitude=Decimal(str(lng)),
            ))
        Store.objects.bulk_create(batch, batch_size=5000)
        for pk, lat, lng in Store.objects.values_list('id', 'latitude', 'longitude'):
            cls.coords[pk] = (float(lat), float(lng))
        with connection.cursor() as cur:
            cur.execute('ANALYZE stores_store')

    def explain(self, sql, params=None):
        with connection.cursor() as cur:
            cur.execute('EXPLAIN ' + sql, params or [])
            return '\n'.join(r[0] for r in cur.fetchall())

    def test_generated_column_populated_for_all_rows(self):
        with connection.cursor() as cur:
            cur.execute('SELECT count(*), count(location) FROM stores_store')
            self.assertEqual(cur.fetchone(), (N, N))

    def test_planner_uses_gist_for_radius_query_without_forcing(self):
        plan = self.explain(
            "SELECT id FROM stores_store WHERE ST_DWithin(location, "
            "ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography, 5000)", [CENTER[1], CENTER[0]])
        print('\nPERF plan (radius 5km):\n' + plan)
        self.assertIn('stores_store_location_gist', plan)

    def test_nearest_300_matches_bruteforce_haversine(self):
        t0 = time.perf_counter()
        got = [s.id for s in nearest_stores(Store.objects.all(), CENTER[0], CENTER[1], None, 300)]
        elapsed = time.perf_counter() - t0
        expected = sorted(self.coords, key=lambda pk: haversine_km(*CENTER, *self.coords[pk]))[:300]
        overlap = len(set(got) & set(expected))
        print(f'\nPERF nearest_stores no-radius over {N}: {elapsed * 1000:.0f} ms, overlap {overlap}/300')
        self.assertEqual(len(got), 300)
        self.assertGreaterEqual(overlap, 294)     # فقط جابه‌جایی مرز sphere/spheroid مجاز است

    def test_nearest_without_radius_uses_knn_index_not_sort(self):
        p = Point(CENTER[1], CENTER[0], srid=4326)
        qs = nearest_stores(Store.objects.all(), CENTER[0], CENTER[1], None, 300)
        sql, params = qs.query.sql_with_params()
        plan = self.explain(sql, params)
        print('\nPERF plan (nearest 300, no radius):\n' + plan)
        self.assertIn('stores_store_location_gist', plan)   # KNN از روی ایندکس
        self.assertIn('Order By', plan)
        self.assertNotIn('->  Sort', plan)      # مرتب‌سازی کامل نباید باشد (Incremental Sort مجاز است)

    def test_api_stays_bounded_and_query_count_small(self):
        url = reverse('stores:nearby_json')
        for params in ({'lat': str(CENTER[0]), 'lng': str(CENTER[1])},
                       {'lat': str(CENTER[0]), 'lng': str(CENTER[1]), 'r': '10'}):
            t0 = time.perf_counter()
            with CaptureQueriesContext(connection) as ctx:
                resp = self.client.get(url, params)
            elapsed = time.perf_counter() - t0
            print(f'\nPERF api {params}: {elapsed * 1000:.0f} ms, {len(ctx)} queries, count={resp.json()["count"]}')
            self.assertEqual(resp.status_code, 200)
            self.assertLessEqual(resp.json()['count'], 300)
            self.assertLess(len(ctx), 10)
    