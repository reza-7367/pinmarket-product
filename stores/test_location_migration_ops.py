"""عملیات و سازگاری مایگریشن‌های مکانی روی PostGIS واقعی (stores.0015 / accounts.0004).

این تست‌ها ادعاهای عملیاتی مستند را اندازه می‌گیرند، نه فقط تکرار می‌کنند:
- افزودن ستون STORED generated جدول را کامل بازنویسی می‌کند (relfilenode عوض می‌شود)،
- قفل ACCESS EXCLUSIVE تا پایان تراکنش مایگریشن نگه داشته می‌شود،
- مختصات قدیمیِ خارج از بازه/ناقص در ستون جغرافیایی NULL می‌شوند (تست‌های test_location_coordinate_guard)،
- ستون مشتق‌شده از بیرون نوشتنی نیست.
مایگریشن‌ها داخل تراکنش تست اجرا می‌شوند (DDL در PostgreSQL تراکنشی است) و با rollback برمی‌گردند.
"""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import DatabaseError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import tag

from accounts.models import UserAddress

from . import test_location_field as base
from .models import Store

User = get_user_model()

STORES = ('stores', '0014_storeeditrequest', '0015_store_location_generated')
ACCOUNTS = ('accounts', '0003_useraddress_latitude_longitude', '0004_useraddress_location_generated')


def sql(query, params=None):
    with connection.cursor() as cur:
        cur.execute(query, params or [])
        return cur.fetchall()


def relfilenode(table):
    return sql("SELECT relfilenode FROM pg_class WHERE relname = %s AND relkind = 'r'", [table])[0][0]


def lock_modes(table):
    return {row[0] for row in sql(
        "SELECT l.mode FROM pg_locks l JOIN pg_class c ON c.oid = l.relation "
        "WHERE c.relname = %s AND l.pid = pg_backend_pid() AND l.granted", [table])}


@tag('geo')
class LocationMigrationOpsTests(base.StoreLocationFieldTestCase):

    def _migrate(self, app, name):
        MigrationExecutor(connection).migrate([(app, name)])

    def _settle_deferred_triggers(self):
        # trigger های FK معلق داخل تراکنش تست جلوی ALTER TABLE را می‌گیرند
        with connection.cursor() as cur:
            cur.execute('SET CONSTRAINTS ALL IMMEDIATE')

    def test_stores_0015_rewrites_table_and_holds_access_exclusive_lock(self):
        self.make('ops1', *base.TEHRAN)
        self.make('ops2', None, None)
        self._settle_deferred_triggers()
        app, before, after = STORES
        self._migrate(app, before)
        node_before = relfilenode('stores_store')
        self._migrate(app, after)
        self.assertNotEqual(node_before, relfilenode('stores_store'),
                            'adding a STORED generated column must rewrite the table (documented in the migration)')
        # قفل تا پایان تراکنش مایگریشن نگه داشته می‌شود (در تست = تا پایان تراکنش تست)
        self.assertIn('AccessExclusiveLock', lock_modes('stores_store'))
        self.assertEqual(sql('SELECT count(*) FROM stores_store')[0][0], 2)

    def test_accounts_0004_rewrites_table_and_holds_access_exclusive_lock(self):
        user = User.objects.create_user(mobile='+989121234599', password='x')
        for title, lat, lng in (('a', Decimal('35.689200'), Decimal('51.389000')), ('b', None, None)):
            UserAddress.objects.create(user=user, title=title, full_name='n', phone_number='09121234599',
                                       province='p', city='c', address='x', latitude=lat, longitude=lng)
        self._settle_deferred_triggers()
        app, before, after = ACCOUNTS
        self._migrate(app, before)
        node_before = relfilenode('accounts_useraddress')
        self._migrate(app, after)
        self.assertNotEqual(node_before, relfilenode('accounts_useraddress'))
        self.assertIn('AccessExclusiveLock', lock_modes('accounts_useraddress'))
        self.assertEqual(sql('SELECT count(*) FROM accounts_useraddress')[0][0], 2)

    def test_generated_location_cannot_be_written_directly(self):
        store = self.make('ops3', *base.TEHRAN)
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                sql('UPDATE stores_store SET location = NULL WHERE id = %s RETURNING id', [store.id])
        self.assertIsNotNone(sql('SELECT location FROM stores_store WHERE id = %s', [store.id])[0][0])
