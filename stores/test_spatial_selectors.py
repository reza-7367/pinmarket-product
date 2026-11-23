"""PR-6: انتخاب مکانی با PostGIS در nearby API؛ خروجی باید با مسیر قدیمی (rank_stores روی همه) هم‌خوان بماند."""
import math
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase, tag
from django.urls import reverse

from common.geo import haversine_km

from .location import rank_stores
from .models import Store, StoreCategory, StoreWeeklyHours, Vendor

User = get_user_model()
LAT0, LNG0 = 35.60, 51.39
KM_PER_DEG_LAT = 2 * math.pi * 6371.0088 / 360


def make_store(vendor, i, lat, lng, **extra):
    store = Store.objects.create(
        vendor=vendor, name=f'فروشگاه {i:02d}', slug=f'sel-store-{i}', neighborhood='m', address='a',
        phone_number='09121234567', is_active=True, latitude=Decimal(str(round(lat, 6))),
        longitude=Decimal(str(round(lng, 6))), **extra,
    )
    StoreWeeklyHours.objects.bulk_create([
        StoreWeeklyHours(store=store, day_of_week=d, status=StoreWeeklyHours.Status.OPEN_24H)
        for d in range(7)
    ])
    return store


@tag('geo')
class NearbySelectorTests(TestCase):
    url = None

    @classmethod
    def setUpTestData(cls):
        user = User.objects.create_user(mobile='+989121234567', password='x')
        cls.vendor = Vendor.objects.create(user=user, name='v')
        cls.cat = StoreCategory.objects.create(name='c', slug='cat-a')

    def setUp(self):
        self.url = reverse('stores:nearby_json')

    def mixed_stores(self, n=15):
        stores = []
        for i in range(n):
            extra = {}
            if i % 4 == 0:
                extra['is_open'] = False                       # بسته (کلید دستی)
            if i % 3 == 0:
                extra['delivery_radius_km'] = Decimal('3.0')   # بعضی خارج از محدوده‌ی ارسال می‌شوند
            s = make_store(self.vendor, i, LAT0 + i * 0.01, LNG0 + (i % 5) * 0.004, **extra)
            if i % 2 == 0:
                s.categories.add(self.cat)
            stores.append(s)
        return stores

    def api_ids(self, **params):
        params = {'lat': str(LAT0), 'lng': str(LNG0), **params}
        resp = self.client.get(self.url, params)
        self.assertEqual(resp.status_code, 200)
        return [row['id'] for row in resp.json()['stores']]

    def old_path_ids(self, radius=None, category=None):
        qs = Store.objects.filter(is_active=True, latitude__isnull=False, longitude__isnull=False)
        if category:
            qs = qs.filter(categories__slug=category, categories__is_active=True).distinct()
        ranked = rank_stores(qs, {'lat': LAT0, 'lng': LNG0, 'label': ''}, radius)
        return [s.id for s in ranked][:300]

    def test_parity_with_previous_ranking_no_filters(self):
        self.mixed_stores()
        self.assertEqual(self.api_ids(), self.old_path_ids())

    def test_parity_with_radius(self):
        self.mixed_stores()
        got = self.api_ids(r='5')
        self.assertEqual(got, self.old_path_ids(radius=5))
        self.assertTrue(0 < len(got) < 15)

    def test_parity_with_category(self):
        self.mixed_stores()
        got = self.api_ids(category='cat-a')
        self.assertEqual(got, self.old_path_ids(category='cat-a'))
        self.assertTrue(0 < len(got) < 15)

    def test_limit_keeps_nearest_n_then_ranks(self):
        stores = [make_store(self.vendor, i, LAT0 + i * 0.01, LNG0) for i in range(12)]
        with mock.patch('stores.location_views.MAX_API_STORES', 5):
            got = self.api_ids()
        self.assertEqual(got, [s.id for s in stores[:5]])   # همه باز → ترتیب = نزدیک‌ترین‌ها

    def test_documented_behaviour_above_limit_open_store_beyond_nth_is_not_shown(self):
        """DM-083: بیش از N فروشگاه → ابتدا N نزدیک‌ترین، بعد مرتب‌سازی «بازها اول» (تغییر آگاهانه نسبت به قبل)."""
        closed = [make_store(self.vendor, i, LAT0 + i * 0.01, LNG0, is_open=False) for i in range(5)]
        far_open = make_store(self.vendor, 9, LAT0 + 0.5, LNG0)
        with mock.patch('stores.location_views.MAX_API_STORES', 5):
            got = self.api_ids()
        self.assertEqual(set(got), {s.id for s in closed})
        self.assertNotIn(far_open.id, got)

    def test_stores_without_coordinates_never_appear(self):
        self.mixed_stores(3)
        Store.objects.create(
            vendor=self.vendor, name='x', slug='no-coords', neighborhood='m', address='a',
            phone_number='09121234567', is_active=True)
        self.assertEqual(len(self.api_ids()), 3)

    def test_inactive_store_excluded(self):
        stores = self.mixed_stores(3)
        Store.objects.filter(pk=stores[0].pk).update(is_active=False)
        self.assertNotIn(stores[0].id, self.api_ids())

    def test_radius_boundary_uses_haversine_not_postgis_spheroid(self):
        """۴٫۹۹۹ کیلومتر (haversine) شرقی داخل شعاع ۵ است، هرچند spheroid آن را کمی بیش از ۵ می‌سنجد."""
        dlng = 4.999 / (KM_PER_DEG_LAT * math.cos(math.radians(LAT0)))
        inside = make_store(self.vendor, 1, LAT0, LNG0 + dlng)
        dlat_out = 5.02 / KM_PER_DEG_LAT
        outside = make_store(self.vendor, 2, LAT0 + dlat_out, LNG0)
        self.assertLessEqual(haversine_km(LAT0, LNG0, LAT0, LNG0 + dlng), 5)
        self.assertGreater(haversine_km(LAT0, LNG0, LAT0 + dlat_out, LNG0), 5)
        with connection.cursor() as cur:   # نشان می‌دهد چرا پیش‌فیلتر گشاد لازم است
            cur.execute(
                "SELECT ST_Distance(location, ST_SetSRID(ST_MakePoint(%s,%s),4326)::geography) "
                "FROM stores_store WHERE id=%s", [LNG0, LAT0, inside.id])
            spheroid_m = cur.fetchone()[0]
        self.assertGreater(spheroid_m, 5000)
        got = self.api_ids(r='5')
        self.assertIn(inside.id, got)
        self.assertNotIn(outside.id, got)

    def test_no_active_location_keeps_previous_behaviour(self):
        self.mixed_stores(4)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['count'], 4)
