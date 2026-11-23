"""UserAddress.location: geography(Point,4326) مشتق‌شده از latitude/longitude (PostGIS واقعی)."""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, tag

from common.geo import in_iran

from stores.test_location_field import drop_coordinate_checks

from .models import UserAddress

User = get_user_model()
TEHRAN = ('35.689200', '51.389000')
SHIRAZ = ('29.591800', '52.583700')


def sql(query, params=None):
    with connection.cursor() as cur:
        cur.execute(query, params or [])
        return cur.fetchall()


@tag('geo')
class UserAddressLocationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(mobile='+989121234567', password='x')

    def make(self, title, lat, lng):
        return UserAddress.objects.create(
            user=self.user, title=title, full_name='n', phone_number='09121234567',
            province='p', city='c', address='a', latitude=lat, longitude=lng,
        )

    def test_column_is_generated_geography_point_4326(self):
        rows = sql(
            "SELECT format_type(a.atttypid, a.atttypmod), a.attgenerated FROM pg_attribute a "
            "WHERE a.attrelid = 'accounts_useraddress'::regclass AND a.attname = 'location'")
        self.assertEqual(rows, [('geography(Point,4326)', 's')])

    def test_lat_lng_stay_decimal_source_and_location_is_readonly(self):
        for name in ('latitude', 'longitude'):
            f = UserAddress._meta.get_field(name)
            self.assertEqual((f.max_digits, f.decimal_places, f.null), (9, 6, True))
        loc = UserAddress._meta.get_field('location')
        self.assertTrue(loc.generated)
        self.assertFalse(loc.editable)

    def test_no_gist_index_on_addresses(self):
        defs = sql("SELECT indexdef FROM pg_indexes WHERE tablename = 'accounts_useraddress'")
        self.assertFalse([d for d in defs if 'location' in d[0]])

    def test_lng_lat_order_and_srid(self):
        a = self.make('t', *TEHRAN)
        a.refresh_from_db()
        self.assertEqual(a.location.srid, 4326)
        self.assertAlmostEqual(a.location.x, 51.389, places=6)
        self.assertAlmostEqual(a.location.y, 35.6892, places=6)
        self.assertTrue(in_iran(a.location.y, a.location.x))
        self.assertAlmostEqual(a.location.y, float(Decimal(TEHRAN[0])), places=9)

    def test_null_coordinates_give_null_location(self):
        drop_coordinate_checks()  # one-sided coordinates are legacy-only states since DM-092
        for title, lat, lng in (('n1', None, None), ('n2', TEHRAN[0], None), ('n3', None, TEHRAN[1])):
            a = self.make(title, lat, lng)
            a.refresh_from_db()
            self.assertIsNone(a.location, title)

    def test_recomputed_on_change_and_cleared_when_nulled(self):
        a = self.make('u', *TEHRAN)
        a.latitude, a.longitude = Decimal(SHIRAZ[0]), Decimal(SHIRAZ[1])
        a.save()
        a.refresh_from_db()
        self.assertAlmostEqual(a.location.x, 52.5837, places=6)
        self.assertAlmostEqual(a.location.y, 29.5918, places=6)
        a.latitude = a.longitude = None  # clearing both is the valid way (DM-092)
        a.save()
        a.refresh_from_db()
        self.assertIsNone(a.location)

    def test_existing_rows_are_backfilled_by_migration_0004(self):
        with_coords = self.make('old1', *TEHRAN)
        without = self.make('old2', None, None)
        with connection.cursor() as cur:
            cur.execute('SET CONSTRAINTS ALL IMMEDIATE')

        MigrationExecutor(connection).migrate([('accounts', '0003_useraddress_latitude_longitude')])
        cols = [r[0] for r in sql(
            "SELECT column_name FROM information_schema.columns WHERE table_name='accounts_useraddress'")]
        self.assertNotIn('location', cols)
        self.assertEqual(sql("SELECT count(*) FROM accounts_useraddress")[0][0], 2)

        MigrationExecutor(connection).migrate([('accounts', '0004_useraddress_location_generated')])
        rows = dict(sql("SELECT id, ST_AsText(location::geometry) FROM accounts_useraddress"))
        self.assertEqual(rows[with_coords.id], 'POINT(51.389 35.6892)')
        self.assertIsNone(rows[without.id])
