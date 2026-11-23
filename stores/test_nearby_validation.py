"""اعتبارسنجی ورودی API نقشه: مقدارهای نامعتبر باید 400 بدهند، نه 500 یا نتیجه‌ی بی‌معنی."""
from django.contrib.auth import get_user_model
from django.test import TestCase, tag
from django.urls import reverse

User = get_user_model()


@tag('geo')
class NearbyInputValidationTests(TestCase):
    def setUp(self):
        self.url = reverse('stores:nearby_json')

    def get(self, **params):
        return self.client.get(self.url, params)

    def test_valid_point_and_bbox_ok(self):
        self.assertEqual(self.get(lat='35.7', lng='51.4').status_code, 200)
        r = self.get(south='35', west='51', north='36', east='52')
        self.assertEqual(r.status_code, 200)

    def test_point_outside_wgs84_range_is_400(self):
        for lat, lng in (('95', '51'), ('-91', '51'), ('35', '181'), ('35', '-200')):
            self.assertEqual(self.get(lat=lat, lng=lng).status_code, 400, (lat, lng))

    def test_non_numeric_or_non_finite_point_is_400(self):
        for lat, lng in (('abc', '51'), ('nan', '51'), ('35', 'inf'), ('35', '')):
            self.assertEqual(self.get(lat=lat, lng=lng).status_code, 400, (lat, lng))

    def test_point_outside_iran_but_valid_is_still_accepted(self):
        self.assertEqual(self.get(lat='48.85', lng='2.35').status_code, 200)   # رفتار قبلی حفظ شد

    def test_bbox_beyond_wgs84_range_is_clamped_not_rejected(self):
        """Leaflet روی کپی‌های جهانی نقشه طول‌های بیرون از ±۱۸۰ می‌دهد؛ نباید 400 شود."""
        for params in (
            dict(south='-95', west='-250', north='95', east='250'),
            dict(south='35', west='51', north='36', east='999'),
            dict(south='25', west='170', north='40', east='190'),
        ):
            self.assertEqual(self.get(**params).status_code, 200, params)

    def test_bbox_clamping_still_returns_stores_inside(self):
        from .test_spatial_selectors import make_store
        from .models import Vendor
        vendor = Vendor.objects.create(user=User.objects.create_user(mobile='+989129999999', password='x'), name='v')
        s = make_store(vendor, 1, 35.7, 51.4)
        r = self.get(south='-95', west='-250', north='95', east='250')
        self.assertEqual([row['id'] for row in r.json()['stores']], [s.id])

    def test_bbox_inverted_or_incomplete_is_400(self):
        bad = (
            dict(south='36', west='51', north='35', east='52'),    # south > north
            dict(south='35', west='52', north='36', east='51'),    # west > east
            dict(south='35', west='51', north='36'),               # ناقص
            dict(south='nan', west='51', north='36', east='52'),
        )
        for params in bad:
            self.assertEqual(self.get(**params).status_code, 400, params)
