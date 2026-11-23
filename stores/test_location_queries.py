"""تعداد کوئری رتبه‌بندی فروشگاه‌ها نباید با تعداد فروشگاه‌ها رشد کند (N+1 روی weekly_hours)."""
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase, tag
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .location import rank_stores
from .models import Store, StoreWeeklyHours, Vendor

User = get_user_model()
CENTER = {'lat': 35.70, 'lng': 51.40, 'label': ''}


def make_store(vendor, i):
    store = Store.objects.create(
        vendor=vendor, name=f'فروشگاه {i}', slug=f'q-store-{i}',
        neighborhood='محله', address='آدرس', phone_number='09121234567',
        is_active=True, latitude=f'35.{600 + i}000', longitude=f'51.{300 + i}000',
    )
    StoreWeeklyHours.objects.bulk_create([
        StoreWeeklyHours(store=store, day_of_week=d, status=StoreWeeklyHours.Status.OPEN_24H)
        for d in range(7)
    ])
    return store


def count_queries(fn):
    with CaptureQueriesContext(connection) as ctx:
        result = fn()
    return len(ctx), result


@tag('geo')
class RankStoresQueryCountTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user = User.objects.create_user(mobile='+989121234567', password='x')
        cls.vendor = Vendor.objects.create(user=user, name='v')

    def _ranked_count(self):
        return count_queries(lambda: rank_stores(Store.objects.filter(is_active=True), CENTER))

    def test_query_count_is_constant_in_store_count(self):
        for i in range(2):
            make_store(self.vendor, i)
        few, ranked_few = self._ranked_count()
        for i in range(2, 12):
            make_store(self.vendor, i)
        many, ranked_many = self._ranked_count()
        self.assertEqual(len(ranked_few), 2)
        self.assertEqual(len(ranked_many), 12)
        self.assertEqual(few, many)
        self.assertEqual(many, 2)  # یک کوئری فروشگاه‌ها + یک prefetch ساعات هفتگی

    def test_open_state_still_computed_from_prefetched_hours(self):
        make_store(self.vendor, 1)
        _, ranked = self._ranked_count()
        self.assertTrue(ranked[0].is_open_now)

    def test_nearby_api_query_count_is_constant(self):
        url = reverse('stores:nearby_json')
        params = {'lat': '35.70', 'lng': '51.40'}
        for i in range(2):
            make_store(self.vendor, i)
        few, _ = count_queries(lambda: self.client.get(url, params))
        for i in range(2, 12):
            make_store(self.vendor, i)
        many, resp = count_queries(lambda: self.client.get(url, params))
        self.assertEqual(resp.json()['count'], 12)
        self.assertEqual(few, many)

    def test_no_location_does_not_prefetch_all_stores_hours(self):
        """بدون موقعیت، rank_stores نباید ساعات کاری همه‌ی فروشگاه‌ها را بخواند (فقط یک کوئری فهرست)."""
        for i in range(6):
            make_store(self.vendor, i)
        n, ranked = count_queries(lambda: rank_stores(Store.objects.filter(is_active=True), None))
        self.assertEqual((n, len(ranked)), (1, 6))

    def test_nearby_api_without_location_query_count_is_constant(self):
        url = reverse('stores:nearby_json')
        for i in range(2):
            make_store(self.vendor, i)
        few, _ = count_queries(lambda: self.client.get(url))
        for i in range(2, 12):
            make_store(self.vendor, i)
        many, resp = count_queries(lambda: self.client.get(url))
        self.assertEqual(resp.json()['count'], 12)
        self.assertEqual(few, many)
