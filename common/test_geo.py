"""تست‌های محدوده‌ی ایران در common.geo (بدون نیاز به دیتابیس)."""
import unittest
from decimal import Decimal

from django.test import tag

from common.geo import in_iran, lat_in_iran, lng_in_iran


@tag("geo")
class IranBoundsTests(unittest.TestCase):
    def test_tehran_inside(self):
        self.assertTrue(in_iran(35.69, 51.39))
        self.assertTrue(in_iran(Decimal("35.69"), Decimal("51.39")))

    def test_paris_outside(self):
        self.assertFalse(in_iran(48.85, 2.35))
        self.assertFalse(in_iran(Decimal("48.85"), Decimal("2.35")))

    def test_boundaries_are_inclusive_for_float_and_decimal(self):
        for lat, lng in ((24, 43), (40, 64), (24, 64), (40, 43)):
            self.assertTrue(in_iran(float(lat), float(lng)))
            self.assertTrue(in_iran(Decimal(lat), Decimal(lng)))

    def test_just_outside_boundaries(self):
        self.assertFalse(lat_in_iran(Decimal("23.999999")))
        self.assertFalse(lat_in_iran(Decimal("40.000001")))
        self.assertFalse(lng_in_iran(Decimal("42.999999")))
        self.assertFalse(lng_in_iran(Decimal("64.000001")))

    def test_axes_are_independent(self):
        self.assertTrue(lat_in_iran(35.0))
        self.assertFalse(lng_in_iran(2.0))
        self.assertFalse(in_iran(35.0, 2.0))


if __name__ == "__main__":
    unittest.main()
