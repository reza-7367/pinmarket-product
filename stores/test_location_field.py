"""Store.location: GeneratedField geography(Point,4326) از latitude/longitude + GiST (PostGIS واقعی)."""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.gis.geos import Point
from django.contrib.gis.measure import D
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, tag

from common.geo import haversine_km, in_iran

from .models import Store, Vendor

User = get_user_model()
TEHRAN = ('35.689200', '51.389000')
ISFAHAN = ('32.654600', '51.668000')
SHIRAZ = ('29.591800', '52.583700')


COORDINATE_CHECKS = {
    'stores_store': 'stores_store_lat_lng_wgs84_chk',
    'accounts_useraddress': 'accounts_useraddress_lat_lng_wgs84_chk',
}


def drop_coordinate_checks():
    """
    DM-092 (CHECK ... NOT VALID) rejects one-sided / out-of-range coordinates on INSERT/UPDATE. Tests of the
    generated column on legacy-style rows must be able to create them, so they drop the checks first, inside
    the test transaction (rolled back afterwards). The CHECK itself is tested in test_location_coordinate_guard.
    """
    with connection.cursor() as cur:
        cur.execute('SET CONSTRAINTS ALL IMMEDIATE')
        for table, name in COORDINATE_CHECKS.items():
            cur.execute(f'ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}')


def sql(query, params=None):
    with connection.cursor() as cur:
        cur.execute(query, params or [])
        return cur.fetchall()


@tag('geo')
class StoreLocationFieldTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        user = User.objects.create_user(mobile='+989121234567', password='x')
        cls.vendor = Vendor.objects.create(user=user, name='v')

    def make(self, slug, lat, lng):
        return Store.objects.create(
            vendor=self.vendor, name=slug, slug=slug, neighborhood='m', address='a',
            phone_number='09121234567', is_active=True, latitude=lat, longitude=lng,
        )


@tag('geo')
class StoreLocationSchemaTests(StoreLocationFieldTestCase):
    def test_column_is_generated_geography_point_4326(self):
        rows = sql(
            "SELECT format_type(a.atttypid, a.atttypmod), a.attgenerated FROM pg_attribute a "
            "WHERE a.attrelid = 'stores_store'::regclass AND a.attname = 'location'"
        )
        self.assertEqual(rows, [('geography(Point,4326)', 's')])  # s = STORED generated

    def test_gist_index_exists_in_postgres(self):
        defs = [r[0] for r in sql(
            "SELECT indexdef FROM pg_indexes WHERE indexname = 'stores_store_location_gist'")]
        self.assertEqual(len(defs), 1)
        self.assertIn('USING gist (location)', defs[0])

    def test_latitude_longitude_remain_source_of_truth_decimal_fields(self):
        for name in ('latitude', 'longitude'):
            f = Store._meta.get_field(name)
            self.assertEqual((f.max_digits, f.decimal_places, f.null), (9, 6, True))
        loc = Store._meta.get_field('location')
        self.assertTrue(loc.generated)
        self.assertFalse(loc.editable)

    def test_planner_uses_gist_index_for_dwithin(self):
        self.make('a', *TEHRAN)
        with connection.cursor() as cur:
            cur.execute('SET LOCAL enable_seqscan = off')
            cur.execute(
                "EXPLAIN SELECT id FROM stores_store WHERE ST_DWithin(location, "
                "ST_SetSRID(ST_MakePoint(51.39, 35.69), 4326)::geography, 5000)")
            plan = '\n'.join(r[0] for r in cur.fetchall())
        self.assertIn('stores_store_location_gist', plan)


@tag('geo')
class StoreLocationValueTests(StoreLocationFieldTestCase):
    def test_lng_lat_order_and_srid(self):
        s = self.make('t', *TEHRAN)
        s.refresh_from_db()
        self.assertEqual(s.location.srid, 4326)
        self.assertAlmostEqual(s.location.x, 51.389, places=6)   # x = طول
        self.assertAlmostEqual(s.location.y, 35.6892, places=6)  # y = عرض
        self.assertTrue(in_iran(s.location.y, s.location.x))

    def test_point_matches_decimal_source_within_float_precision(self):
        for slug, (lat, lng) in (('t', TEHRAN), ('i', ISFAHAN), ('s', SHIRAZ)):
            s = self.make(slug, lat, lng)
            s.refresh_from_db()
            self.assertAlmostEqual(s.location.y, float(Decimal(lat)), places=9)
            self.assertAlmostEqual(s.location.x, float(Decimal(lng)), places=9)
            self.assertTrue(sql("SELECT ST_IsValid(location::geometry) FROM stores_store WHERE id=%s", [s.id])[0][0])

    def test_null_coordinates_give_null_location(self):
        drop_coordinate_checks()  # one-sided coordinates are legacy-only states since DM-092
        for slug, lat, lng in (('n1', None, None), ('n2', TEHRAN[0], None), ('n3', None, TEHRAN[1])):
            s = self.make(slug, lat, lng)
            s.refresh_from_db()
            self.assertIsNone(s.location, slug)

    def test_location_recomputed_when_coordinates_change_and_clears_when_nulled(self):
        s = self.make('u', *TEHRAN)
        s.latitude, s.longitude = Decimal(SHIRAZ[0]), Decimal(SHIRAZ[1])
        s.save()
        s.refresh_from_db()
        self.assertAlmostEqual(s.location.x, 52.5837, places=6)
        self.assertAlmostEqual(s.location.y, 29.5918, places=6)
        s.latitude = s.longitude = None  # clearing both is the valid way (DM-092)
        s.save()
        s.refresh_from_db()
        self.assertIsNone(s.location)

    def test_orm_dwithin_uses_meters_on_geography(self):
        self.make('t', *TEHRAN)
        self.make('s', *SHIRAZ)
        near_tehran = Point(51.39, 35.69, srid=4326)
        found = Store.objects.filter(location__dwithin=(near_tehran, D(km=5)))
        self.assertEqual(list(found.values_list('slug', flat=True)), ['t'])

    def test_postgis_distance_via_location_matches_haversine(self):
        a, b = self.make('t', *TEHRAN), self.make('i', *ISFAHAN)
        km = sql(
            "SELECT ST_Distance(x.location, y.location, false) / 1000.0 FROM stores_store x, stores_store y "
            "WHERE x.id=%s AND y.id=%s", [a.id, b.id])[0][0]
        expected = haversine_km(float(TEHRAN[0]), float(TEHRAN[1]), float(ISFAHAN[0]), float(ISFAHAN[1]))
        self.assertAlmostEqual(float(km), expected, delta=0.005)


@tag('geo')
class StoreLocationMigrationCompatibilityTests(StoreLocationFieldTestCase):
    """رکوردهای موجود پیش از مایگریشن 0015 بعد از اعمال آن باید location درست بگیرند."""

    def test_existing_rows_are_backfilled_by_migration_0015(self):
        with_coords = self.make('old1', *TEHRAN)
        without = self.make('old2', None, None)
        # trigger های FK معلق داخل تراکنش تست جلوی ALTER TABLE را می‌گیرند
        with connection.cursor() as cur:
            cur.execute('SET CONSTRAINTS ALL IMMEDIATE')

        executor = MigrationExecutor(connection)
        executor.migrate([('stores', '0014_storeeditrequest')])
        cols = [r[0] for r in sql(
            "SELECT column_name FROM information_schema.columns WHERE table_name='stores_store'")]
        self.assertNotIn('location', cols)            # حالت «قبل از مایگریشن»
        self.assertEqual(sql("SELECT count(*) FROM stores_store")[0][0], 2)

        executor = MigrationExecutor(connection)
        executor.migrate([('stores', '0015_store_location_generated')])
        rows = dict(sql("SELECT id, ST_AsText(location::geometry) FROM stores_store"))
        self.assertEqual(rows[with_coords.id], 'POINT(51.389 35.6892)')
        self.assertIsNone(rows[without.id])
