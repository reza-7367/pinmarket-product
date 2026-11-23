"""DM-090: ستون generated جغرافیایی برای مختصات ناقص/خارج از بازه NULL است (نه نقطهٔ پیچانده‌شده).

تست‌ها روی PostGIS واقعی اجرا می‌شوند و مستقل از هم‌اند:
- ناقص (فقط lat یا فقط lng)، خارج از بازه (مرز دقیق و مقادیر دور)، NaN، 0,0 و مرزهای معتبر؛
- Decimalهای اصلی هیچ‌وقت تغییر نمی‌کنند؛
- لایهٔ مدل (clean) و فرم‌های ورودی داده‌ی نامعتبر را رد می‌کنند؛
- مایگریشن با داده‌ی ترکیبی (معتبر/نامعتبر/ناقص/NULL) رکوردها را حذف یا دستکاری نمی‌کند.
"""
import importlib
from decimal import Decimal
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import SimpleTestCase, TestCase, tag

from accounts.forms import UserAddressForm
from accounts.models import UserAddress
from common.spatial import validate_coordinate_pair

from . import test_location_field as base
from .models import Store

User = get_user_model()

# (برچسب، lat، lng، انتظار: «point» یا None)
CASES = [
    ('tehran', '35.689200', '51.389000', 'point'),
    ('zero-zero', '0.000000', '0.000000', 'point'),          # در بازهٔ WGS84 معتبر است؛ ورودی کاربر با in_iran رد می‌شود
    ('max-edge', '90.000000', '180.000000', 'point'),
    ('min-edge', '-90.000000', '-180.000000', 'point'),
    ('lat-only', '35.689200', None, None),
    ('lng-only', None, '51.389000', None),
    ('both-null', None, None, None),
    ('lat-just-over', '90.000001', '51.389000', None),
    ('lat-just-under', '-90.000001', '51.389000', None),
    ('lng-just-over', '35.689200', '180.000001', None),
    ('lng-just-under', '35.689200', '-180.000001', None),
    ('legacy-far-1', '95.000000', '200.000000', None),        # قبلاً به 85,-160 پیچانده می‌شد
    ('legacy-far-2', '500.000000', '-500.000000', None),      # قبلاً به 40,-140
    ('max-numeric', '999.999999', '-999.999999', None),
]


CHECKS = base.COORDINATE_CHECKS
drop_coordinate_checks = base.drop_coordinate_checks


def check_state(table):
    rows = base.sql(
        'SELECT convalidated, pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = %s AND conrelid = %s::regclass',
        [CHECKS[table], table])
    return rows[0] if rows else None


def add_check_sql(app, migration):
    return importlib.import_module(f'{app}.migrations.{migration}').ADD_SQL


def location_of(table, pk):
    return base.sql(
        f'SELECT ST_X(location::geometry), ST_Y(location::geometry) FROM {table} WHERE id = %s', [pk]
    )[0]


def decimals_of(table, pk):
    return base.sql(f'SELECT latitude, longitude FROM {table} WHERE id = %s', [pk])[0]


@tag('geo')
class StoreCoordinateGuardTests(base.StoreLocationFieldTestCase):
    def setUp(self):
        drop_coordinate_checks()

    def test_matrix_stores(self):
        for slug, lat, lng, expect in CASES:
            with self.subTest(case=slug):
                store = self.make(slug, lat, lng)
                x, y = location_of('stores_store', store.pk)
                if expect == 'point':
                    self.assertEqual((x, y), (float(lng), float(lat)))
                else:
                    self.assertIsNone(x)
                    self.assertIsNone(y)
                # منبع حقیقت دست‌نخورده است
                want = (None if lat is None else Decimal(lat), None if lng is None else Decimal(lng))
                self.assertEqual(decimals_of('stores_store', store.pk), want)
                store.refresh_from_db()
                self.assertEqual((store.latitude, store.longitude), want)
                self.assertEqual(store.location is not None, expect == 'point')

    def test_update_to_invalid_nulls_location_and_back(self):
        store = self.make('upd', *base.TEHRAN)
        self.assertIsNotNone(location_of('stores_store', store.pk)[0])
        Store.objects.filter(pk=store.pk).update(latitude=Decimal('95'), longitude=Decimal('51.389'))
        self.assertEqual(location_of('stores_store', store.pk), (None, None))
        Store.objects.filter(pk=store.pk).update(latitude=Decimal('35.6892'))
        self.assertEqual(location_of('stores_store', store.pk), (51.389, 35.6892))

    def test_nan_coordinates_give_null_location(self):
        # numeric پستگرس NaN را نگه می‌دارد و NaN از همهٔ مقادیر بزرگ‌تر است
        store = self.make('nan', *base.TEHRAN)
        base.sql("UPDATE stores_store SET latitude = 'NaN'::numeric WHERE id = %s RETURNING id", [store.pk])
        self.assertEqual(location_of('stores_store', store.pk), (None, None))

    def test_invalid_rows_are_excluded_from_spatial_queries(self):
        ok = self.make('ok', *base.TEHRAN)
        wrapped = self.make('wrapped', '95.000000', '200.000000')
        self.assertEqual(location_of('stores_store', wrapped.pk), (None, None))
        rows = base.sql(
            "SELECT id FROM stores_store WHERE ST_DWithin(location, "
            "ST_SetSRID(ST_MakePoint(51.389, 35.6892), 4326)::geography, 1000000)")
        self.assertEqual([r[0] for r in rows], [ok.pk])


@tag('geo')
class UserAddressCoordinateGuardTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(mobile='+989121234568', password='x')

    def setUp(self):
        drop_coordinate_checks()

    def make(self, title, lat, lng):
        return UserAddress.objects.create(
            user=self.user, title=title, full_name='n', phone_number='09121234568',
            province='p', city='c', address='x', latitude=lat, longitude=lng)

    def test_matrix_addresses(self):
        for slug, lat, lng, expect in CASES:
            with self.subTest(case=slug):
                addr = self.make(slug, lat, lng)
                x, y = location_of('accounts_useraddress', addr.pk)
                if expect == 'point':
                    self.assertEqual((x, y), (float(lng), float(lat)))
                else:
                    self.assertEqual((x, y), (None, None))
                want = (None if lat is None else Decimal(lat), None if lng is None else Decimal(lng))
                self.assertEqual(decimals_of('accounts_useraddress', addr.pk), want)


class ValidateCoordinatePairTests(SimpleTestCase):
    def test_accepts_valid_empty_and_boundary(self):
        for lat, lng in ((None, None), (0, 0), ('35.7', '51.4'), (90, 180), (-90, -180), (Decimal('35.689200'), Decimal('51.389'))):
            validate_coordinate_pair(lat, lng)

    def test_rejects_incomplete_out_of_range_and_non_finite(self):
        for lat, lng in ((35, None), (None, 51), (90.000001, 0), (-91, 0), (0, 180.5), (0, -181),
                         (95, 200), (Decimal('NaN'), 51), (35, Decimal('Infinity')), ('abc', '1')):
            with self.subTest(lat=lat, lng=lng), self.assertRaises(ValidationError):
                validate_coordinate_pair(lat, lng)

    def test_model_clean_hooks_use_the_validator(self):
        for model in (Store, UserAddress):
            model(latitude=Decimal('35.7'), longitude=Decimal('51.4')).clean()
            model().clean()
            with self.subTest(model=model.__name__), self.assertRaises(ValidationError):
                model(latitude=Decimal('95'), longitude=Decimal('51.4')).clean()
            with self.subTest(model=model.__name__, kind='incomplete'), self.assertRaises(ValidationError):
                model(latitude=Decimal('35.7')).clean()


@tag('geo')
class AddressFormWritePathTests(TestCase):
    """مسیر ورود کاربر: ناقص، خارج از بازه و 0,0 (خارج از ایران) رد می‌شوند و خطا روی latitude می‌نشیند."""

    def form(self, lat, lng):
        return UserAddressForm(data={
            'title': 't', 'full_name': 'n', 'phone_number': '09121234567', 'province': 'p', 'city': 'c',
            'address': 'addr', 'latitude': lat, 'longitude': lng})

    def test_rejects_invalid_coordinates(self):
        for lat, lng in (('35.7', ''), ('', '51.4'), ('95', '200'), ('0', '0'), ('48.85', '2.35'), ('-91', '51')):
            with self.subTest(lat=lat, lng=lng):
                f = self.form(lat, lng)
                self.assertFalse(f.is_valid())
                self.assertIn('latitude', f.errors)

    def test_accepts_valid_and_empty(self):
        for lat, lng in (('35.689200', '51.389000'), ('', '')):
            with self.subTest(lat=lat, lng=lng):
                f = self.form(lat, lng)
                f.is_valid()
                self.assertNotIn('latitude', f.errors)


@tag('geo')
class CoordinateMigrationDataTests(base.StoreLocationFieldTestCase):
    """مایگریشن روی داده‌ی ترکیبی: هیچ ردیفی حذف/تغییر نمی‌کند؛ فقط location محاسبه می‌شود."""

    def _settle(self):
        with connection.cursor() as cur:
            cur.execute('SET CONSTRAINTS ALL IMMEDIATE')

    def setUp(self):
        drop_coordinate_checks()

    def test_stores_0015_on_mixed_data(self):
        made = {slug: self.make(slug, lat, lng).pk for slug, lat, lng, _ in CASES}
        before = {pk: decimals_of('stores_store', pk) for pk in made.values()}
        self._settle()
        executor = MigrationExecutor(connection)
        executor.migrate([('stores', '0014_storeeditrequest')])
        cols = {r[0] for r in base.sql(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'stores_store'")}
        self.assertNotIn('location', cols)  # برگشت‌پذیری: ستون مشتق حذف شد
        self.assertEqual(base.sql('SELECT count(*) FROM stores_store')[0][0], len(CASES))
        self.assertEqual({pk: decimals_of('stores_store', pk) for pk in made.values()}, before)
        MigrationExecutor(connection).migrate([('stores', '0015_store_location_generated')])
        for slug, lat, lng, expect in CASES:
            with self.subTest(case=slug):
                got = location_of('stores_store', made[slug])
                self.assertEqual(got, (float(lng), float(lat)) if expect == 'point' else (None, None))
        self.assertEqual({pk: decimals_of('stores_store', pk) for pk in made.values()}, before)
        self.assertEqual(base.sql('SELECT count(*) FROM stores_store')[0][0], len(CASES))
        # 0016: NOT VALID check is added although invalid rows exist; nothing is scanned, changed or deleted
        self._settle()
        MigrationExecutor(connection).migrate([('stores', '0016_store_coordinates_check_not_valid')])
        self.assertEqual(check_state('stores_store')[0], False)
        self.assertEqual({pk: decimals_of('stores_store', pk) for pk in made.values()}, before)
        self.assertEqual(base.sql('SELECT count(*) FROM stores_store')[0][0], len(CASES))
        MigrationExecutor(connection).migrate([('stores', '0015_store_location_generated')])  # reverse
        self.assertIsNone(check_state('stores_store'))
        self.assertEqual({pk: decimals_of('stores_store', pk) for pk in made.values()}, before)

    def test_accounts_0004_on_mixed_data(self):
        user = User.objects.create_user(mobile='+989121234570', password='x')
        made = {}
        for slug, lat, lng, _ in CASES:
            made[slug] = UserAddress.objects.create(
                user=user, title=slug, full_name='n', phone_number='09121234570', province='p', city='c',
                address='x', latitude=lat, longitude=lng).pk
        before = {pk: decimals_of('accounts_useraddress', pk) for pk in made.values()}
        self._settle()
        MigrationExecutor(connection).migrate([('accounts', '0003_useraddress_latitude_longitude')])
        self.assertEqual(base.sql('SELECT count(*) FROM accounts_useraddress')[0][0], len(CASES))
        MigrationExecutor(connection).migrate([('accounts', '0004_useraddress_location_generated')])
        for slug, lat, lng, expect in CASES:
            with self.subTest(case=slug):
                got = location_of('accounts_useraddress', made[slug])
                self.assertEqual(got, (float(lng), float(lat)) if expect == 'point' else (None, None))
        self.assertEqual({pk: decimals_of('accounts_useraddress', pk) for pk in made.values()}, before)
        self._settle()
        MigrationExecutor(connection).migrate([('accounts', '0005_useraddress_coordinates_check_not_valid')])
        self.assertEqual(check_state('accounts_useraddress')[0], False)
        self.assertEqual({pk: decimals_of('accounts_useraddress', pk) for pk in made.values()}, before)
        MigrationExecutor(connection).migrate([('accounts', '0004_useraddress_location_generated')])  # reverse
        self.assertIsNone(check_state('accounts_useraddress'))
        self.assertEqual({pk: decimals_of('accounts_useraddress', pk) for pk in made.values()}, before)


@tag('geo')
class InvalidCoordinateReportCommandTests(base.StoreLocationFieldTestCase):
    def setUp(self):
        drop_coordinate_checks()

    def test_report_counts_and_samples_without_changing_data(self):
        for slug, lat, lng, _ in CASES:
            self.make(slug, lat, lng)
        before = base.sql('SELECT id, latitude, longitude FROM stores_store ORDER BY id')
        out = StringIO()
        call_command('report_invalid_coordinates', '--limit', '5', stdout=out)
        text = out.getvalue()
        self.assertIn('== stores_store', text)
        self.assertIn('incomplete: 2', text)       # lat-only, lng-only
        self.assertIn('out_of_range: 7', text)     # over/under ×4 + legacy-far ×2 + max-numeric
        self.assertIn('zero_zero: 1', text)
        self.assertIn('latitude=95.000000 longitude=200.000000', text)
        self.assertEqual(base.sql('SELECT id, latitude, longitude FROM stores_store ORDER BY id'), before)

    def test_fail_on_invalid_exit_code(self):
        self.make('bad', '95.000000', '200.000000')
        with self.assertRaises(SystemExit):
            call_command('report_invalid_coordinates', '--fail-on-invalid', stdout=StringIO())
        self.assertEqual(Store.objects.count(), 1)


@tag('geo')
class CoordinateCheckConstraintTests(base.StoreLocationFieldTestCase):
    """DM-092: CHECK (NOT VALID) rejects invalid coordinates on new INSERT/UPDATE; legacy rows are not scanned."""

    def make_address(self, title, lat, lng):
        user = getattr(self, '_addr_user', None)
        if user is None:
            user = self._addr_user = User.objects.create_user(mobile='+989121234571', password='x')
        return UserAddress.objects.create(
            user=user, title=title, full_name='n', phone_number='09121234571', province='p', city='c',
            address='x', latitude=lat, longitude=lng)

    def test_constraints_exist_and_are_not_validated(self):
        for table in CHECKS:
            with self.subTest(table=table):
                validated, definition = check_state(table)
                self.assertFalse(validated)  # NOT VALID: VALIDATE is a later, post-audit step
                for fragment in ('latitude', 'longitude', 'NaN', '90', '180'):
                    self.assertIn(fragment, definition)

    def test_invalid_inserts_are_rejected(self):
        bad = [(c[0], c[1], c[2]) for c in CASES if c[3] is None and not (c[1] is None and c[2] is None)]
        self.assertGreaterEqual(len(bad), 7)
        for slug, lat, lng in bad:
            with self.subTest(table='stores_store', case=slug), self.assertRaises(IntegrityError), transaction.atomic():
                self.make('s-' + slug, lat, lng)
            with self.subTest(table='accounts_useraddress', case=slug), self.assertRaises(IntegrityError), transaction.atomic():
                self.make_address('a-' + slug, lat, lng)

    def test_valid_and_empty_inserts_are_accepted(self):
        for slug, lat, lng, expect in CASES:
            if expect == 'point' or (lat is None and lng is None):
                with self.subTest(case=slug):
                    self.make('s-' + slug, lat, lng)
                    self.make_address('a-' + slug, lat, lng)

    def test_invalid_updates_are_rejected(self):
        store = self.make('upd-ok', *base.TEHRAN)
        addr = self.make_address('upd-ok', '35.6892', '51.389')
        for model, obj in ((Store, store), (UserAddress, addr)):
            for lat, lng in ((Decimal('95'), Decimal('51.389')), (Decimal('35.6'), None), (None, Decimal('51.389')),
                             (Decimal('35.6'), Decimal('181'))):
                with self.subTest(model=model.__name__, lat=lat, lng=lng), self.assertRaises(IntegrityError), transaction.atomic():
                    model.objects.filter(pk=obj.pk).update(latitude=lat, longitude=lng)
        for table, obj in (('stores_store', store), ('accounts_useraddress', addr)):
            with self.subTest(table=table, kind='NaN'), self.assertRaises(IntegrityError), transaction.atomic():
                base.sql(f"UPDATE {table} SET latitude = 'NaN'::numeric WHERE id = %s RETURNING id", [obj.pk])
        store.refresh_from_db()
        self.assertEqual((store.latitude, store.longitude), (Decimal(base.TEHRAN[0]), Decimal(base.TEHRAN[1])))

    def test_valid_updates_and_clearing_are_accepted(self):
        store = self.make('upd2', *base.TEHRAN)
        Store.objects.filter(pk=store.pk).update(latitude=Decimal('90'), longitude=Decimal('-180'))
        Store.objects.filter(pk=store.pk).update(latitude=None, longitude=None)
        store.refresh_from_db()
        self.assertIsNone(store.location)

    def test_legacy_invalid_row_is_kept_but_blocks_unrelated_updates_until_fixed(self):
        # عواقب NOT VALID (مستند در migration): ردیف قدیمیِ نامعتبر حذف/دست‌کاری نمی‌شود، ولی هر UPDATE
        # روی آن (حتی نام) تا اصلاح مختصات رد می‌شود. این رفتار عمدی است و در اسناد عملیاتی آمده.
        drop_coordinate_checks()
        legacy = self.make('legacy', '95.000000', '200.000000')
        with connection.cursor() as cur:
            cur.execute('SET CONSTRAINTS ALL IMMEDIATE')
            cur.execute(add_check_sql('stores', '0016_store_coordinates_check_not_valid'))
        self.assertEqual(check_state('stores_store')[0], False)
        self.assertEqual(decimals_of('stores_store', legacy.pk), (Decimal('95.000000'), Decimal('200.000000')))
        with self.assertRaises(IntegrityError), transaction.atomic():
            Store.objects.filter(pk=legacy.pk).update(name='renamed')
        Store.objects.filter(pk=legacy.pk).update(name='renamed', latitude=Decimal('35.7'), longitude=Decimal('51.4'))
        Store.objects.filter(pk=legacy.pk).update(name='renamed-again')
        self.assertEqual(Store.objects.filter(name='renamed-again').count(), 1)
