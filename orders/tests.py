from django.contrib.auth import get_user_model
User = get_user_model()
from django.test import TestCase, TransactionTestCase
from django.urls import reverse

from stores.models import Product, Store, Vendor, StoreMembership, StoreCategory

from .models import Order, OrderItem, VendorOrder
from .services import PaymentError, cancel_unpaid_order, finalize_payment


class BaseCase(TestCase):
    def setUp(self):
        self.buyer = User.objects.create_user('09120000001', password='pass12345!')
        self.other = User.objects.create_user('09120000002', password='pass12345!')
        self.owner = User.objects.create_user('09120000003', password='pass12345!')
        self.vendor = Vendor.objects.create(user=self.owner, name=self.owner.mobile)
        self.store = Store.objects.create(
            vendor=self.vendor, name='تست', slug='test-store', neighborhood='م',
            address='آدرس', phone_number='021', is_active=True,
        )
        StoreMembership.objects.create(
            store=self.store, user=self.owner, role=StoreMembership.Role.OWNER,
        )
        self.product = Product.objects.create(
            store=self.store, name='شیر', price=1000, stock=5, is_active=True
        )

    def make_order(self, user=None, qty=1, paid=False):
        order = Order.objects.create(
            user=user or self.buyer, first_name='a', last_name='b',
            phone_number='09121234567', address='x', paid=paid,
        )
        vo = VendorOrder.objects.create(order=order, store=self.store, status='pending')
        OrderItem.objects.create(vendor_order=vo, product=self.product, price=1000, quantity=qty)
        return order, vo


class SecurityTests(BaseCase):
    def test_track_hides_other_users_orders(self):
        order, _ = self.make_order(user=self.buyer)
        self.client.force_login(self.other)
        resp = self.client.get(reverse('orders:order_track'), {'order_id': order.id})
        self.assertIsNone(resp.context['order'])

    def test_track_requires_login(self):
        resp = self.client.get(reverse('orders:order_track'), {'order_id': 1})
        self.assertEqual(resp.status_code, 302)

    def test_vendor_does_not_see_unpaid_orders(self):
        _, vo = self.make_order(paid=False)
        self.client.force_login(self.owner)
        resp = self.client.get(reverse('orders:vendor_order_list', args=[self.store.slug]))
        shown = [o for sec in resp.context['sections'] for o in sec['orders']]
        self.assertNotIn(vo, shown)

    def test_login_next_is_not_open_redirect(self):
        resp = self.client.post(reverse('accounts:login'), {
            'username': '09120000001', 'password': 'pass12345!', 'next': 'https://evil.example/',
        })
        self.assertEqual(resp.status_code, 302)
        self.assertNotIn('evil.example', resp.url)

    def test_logout_requires_post(self):
        self.client.force_login(self.buyer)
        self.assertEqual(self.client.get(reverse('accounts:logout')).status_code, 405)


class CheckoutTests(BaseCase):
    def test_order_uses_current_db_price(self):
        self.client.force_login(self.buyer)
        self.client.post(reverse('cart:cart_add', args=[self.product.id]), {'quantity': 1})
        Product.objects.filter(pk=self.product.pk).update(price=2000)  # فروشنده قیمت را عوض کرد
        resp = self.client.post(reverse('orders:order_create'), {
            'first_name': 'علی', 'last_name': 'رضایی',
            'phone_number': '09121234567', 'address': 'تهران، خیابان ولیعصر، پلاک ۱۲',
        })
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(OrderItem.objects.get().price, 2000)

    def test_cannot_add_inactive_product_to_cart(self):
        Product.objects.filter(pk=self.product.pk).update(is_active=False)
        self.client.force_login(self.buyer)
        self.client.post(reverse('cart:cart_add', args=[self.product.id]), {'quantity': 1})
        resp = self.client.get(reverse('cart:cart_detail'))
        self.assertEqual(len(resp.context['cart']), 0)


class PaymentTests(BaseCase):
    def test_finalize_is_idempotent(self):
        order, _ = self.make_order(qty=2)
        finalize_payment(order)
        finalize_payment(order)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 3)
        self.assertTrue(Order.objects.get(pk=order.pk).paid)

    def test_cannot_oversell_last_item(self):
        Product.objects.filter(pk=self.product.pk).update(stock=1)
        first, _ = self.make_order()
        second, _ = self.make_order(user=self.other)
        finalize_payment(first)
        with self.assertRaises(PaymentError):
            finalize_payment(second)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 0)
        self.assertFalse(Order.objects.get(pk=second.pk).paid)  # rollback شده است

    def test_payment_rolls_back_earlier_stock_decrements_on_later_failure(self):
        order, vo = self.make_order(qty=2)

        second_product = Product.objects.create(
            store=self.store,
            name='محصول بدون موجودی',
            price=2000,
            stock=0,
            is_active=True,
        )
        OrderItem.objects.create(
            vendor_order=vo,
            product=second_product,
            price=2000,
            quantity=1,
        )

        with self.assertRaises(PaymentError):
            finalize_payment(order)

        self.product.refresh_from_db()
        second_product.refresh_from_db()
        order.refresh_from_db()

        # کاهش موجودی محصول اول نیز باید همراه تراکنش Rollback شده باشد.
        self.assertEqual(self.product.stock, 5)
        self.assertEqual(second_product.stock, 0)
        self.assertFalse(order.paid)

    def test_payment_rejected_if_any_vendor_order_is_cancelled(self):
        order, cancelled_vo = self.make_order(qty=2)
        VendorOrder.objects.create(order=order, store=self.store, status='pending')

        ok, _ = cancelled_vo.change_status('cancelled')
        self.assertTrue(ok)

        with self.assertRaises(PaymentError):
            finalize_payment(order)

        order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertFalse(order.paid)
        self.assertEqual(self.product.stock, 5)


class StatusTests(BaseCase):
    def test_cancel_after_payment_restores_stock(self):
        order, vo = self.make_order(qty=2)
        finalize_payment(order)
        vo.refresh_from_db()
        ok, _ = vo.change_status('cancelled')
        self.assertTrue(ok)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 5)

    def test_invalid_transition_rejected(self):
        order, vo = self.make_order()
        finalize_payment(order)
        vo.refresh_from_db()
        vo.change_status('cancelled')
        ok, _ = vo.change_status('completed')
        self.assertFalse(ok)

    def test_stale_instance_uses_fresh_database_status(self):
        order, stale_vo = self.make_order()
        fresh_vo = VendorOrder.objects.get(pk=stale_vo.pk)

        self.assertTrue(fresh_vo.change_status('processing')[0])
        self.assertTrue(fresh_vo.change_status('shipped')[0])

        ok, message = stale_vo.change_status('processing')
        self.assertFalse(ok)
        self.assertTrue(message)

        stale_vo.refresh_from_db()
        self.assertEqual(stale_vo.status, 'shipped')
        self.assertEqual(stale_vo.status_logs.count(), 2)

    def test_duplicate_cancellation_does_not_restore_stock_twice_or_log_twice(self):
        order, stale_vo = self.make_order(qty=2)
        finalize_payment(order)

        fresh_vo = VendorOrder.objects.get(pk=stale_vo.pk)
        self.assertTrue(fresh_vo.change_status('cancelled')[0])
        self.assertTrue(stale_vo.change_status('cancelled')[0])

        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 5)
        self.assertEqual(
            VendorOrder.objects.get(pk=stale_vo.pk).status_logs.count(), 1
        )


class StoreHoursTests(BaseCase):
    def test_hours_and_overnight(self):
        import datetime
        from django.utils import timezone
        tz = timezone.get_current_timezone()
        at = lambda h, m=0: datetime.datetime(2026, 10, 30, h, m, tzinfo=tz)
        self.store.opening_time = datetime.time(8, 0)
        self.store.closing_time = datetime.time(22, 0)
        self.assertTrue(self.store.is_within_hours(at(12)))
        self.assertFalse(self.store.is_within_hours(at(23)))
        self.store.opening_time = datetime.time(18, 0)   # بازه‌ی عبوری از نیمه‌شب
        self.store.closing_time = datetime.time(2, 0)
        self.assertTrue(self.store.is_within_hours(at(23)))
        self.assertTrue(self.store.is_within_hours(at(1)))
        self.assertFalse(self.store.is_within_hours(at(12)))

    def test_no_hours_means_always_open(self):
        self.assertTrue(self.store.is_within_hours())

    def _closed_now(self):
        import datetime
        from django.utils import timezone
        now = timezone.localtime()
        # بازه‌ای که شامل همین لحظه نیست
        start = (now + datetime.timedelta(hours=2)).time().replace(second=0, microsecond=0)
        end = (now + datetime.timedelta(hours=3)).time().replace(second=0, microsecond=0)
        Store.objects.filter(pk=self.store.pk).update(opening_time=start, closing_time=end)

    def _order_post(self, extra=None):
        data = {'saved_address': '', 'first_name': 'علی', 'last_name': 'رضایی',
                'phone_number': '09121234567', 'address': 'تهران، خیابان ولیعصر، پلاک ۱۲'}
        data.update(extra or {})
        return self.client.post(reverse('orders:order_create'), data)

    def test_closed_store_requires_choice(self):
        self._closed_now()
        self.client.force_login(self.buyer)
        self.client.post(reverse('cart:cart_add', args=[self.product.id]), {'quantity': 1})
        self._order_post()
        self.assertEqual(Order.objects.count(), 0)        # بدون انتخاب، سفارش ثبت نمی‌شود

    def test_closed_store_wait_marks_vendor_order(self):
        self._closed_now()
        self.client.force_login(self.buyer)
        self.client.post(reverse('cart:cart_add', args=[self.product.id]), {'quantity': 1})
        self._order_post({f'closed_{self.store.id}': 'wait'})
        self.assertTrue(VendorOrder.objects.get().deliver_at_opening)

    def test_closed_store_remove_creates_no_order(self):
        self._closed_now()
        self.client.force_login(self.buyer)
        self.client.post(reverse('cart:cart_add', args=[self.product.id]), {'quantity': 1})
        self._order_post({f'closed_{self.store.id}': 'remove'})
        self.assertEqual(Order.objects.count(), 0)

    def test_saved_address_is_used(self):
        from accounts.models import UserAddress
        addr = UserAddress.objects.create(
            user=self.buyer, title='منزل', full_name='سارا احمدی', phone_number='09120001111',
            province='تهران', city='تهران', address='خیابان آزادی پلاک ۵', postal_code='1234567890',
            is_default=True,
        )
        self.client.force_login(self.buyer)
        self.client.post(reverse('cart:cart_add', args=[self.product.id]), {'quantity': 1})
        self.client.post(reverse('orders:order_create'), {'saved_address': addr.pk})
        order = Order.objects.get()
        self.assertEqual(order.first_name, 'سارا')
        self.assertIn('خیابان آزادی', order.address)


class PaymentFlowTests(BaseCase):
    def test_user_cancel_keeps_order_and_allows_retry(self):
        order, vo = self.make_order()
        self.client.force_login(self.buyer)
        url = reverse('orders:simulate_payment', args=[order.id])
        with self.settings(PAYMENT_SIMULATION=True):
            resp = self.client.post(url, {'action': 'cancel'})
            self.assertEqual(resp.context['reason'], 'user_cancel')
            vo.refresh_from_db()
            self.assertEqual(vo.status, 'pending')           # لغو نشده
            resp = self.client.post(url, {'action': 'success'})
            self.assertTrue(Order.objects.get(pk=order.pk).paid)

    def test_cancel_unpaid_order_cancels_all_vendor_orders(self):
        order, first_vo = self.make_order()
        second_vo = VendorOrder.objects.create(
            order=order, store=self.store, status='pending'
        )

        self.assertTrue(cancel_unpaid_order(order))

        first_vo.refresh_from_db()
        second_vo.refresh_from_db()
        self.assertEqual(first_vo.status, 'cancelled')
        self.assertEqual(second_vo.status, 'cancelled')
        self.assertEqual(first_vo.status_logs.count(), 1)
        self.assertEqual(second_vo.status_logs.count(), 1)

    def test_cancel_unpaid_order_does_not_cancel_paid_order(self):
        order, vo = self.make_order()
        finalize_payment(order)

        self.assertFalse(cancel_unpaid_order(order))

        vo.refresh_from_db()
        order.refresh_from_db()
        self.assertTrue(order.paid)
        self.assertEqual(vo.status, 'pending')


class FieldRuleTests(BaseCase):
    def test_english_name_rejected_and_persian_ok(self):
        from accounts.forms import UserRegisterForm
        base = {'phone_number': '09125550000', 'password1': 'Str0ng!Pass99', 'password2': 'Str0ng!Pass99'}
        bad = UserRegisterForm({**base, 'first_name': 'Ali', 'last_name': 'Reza'})
        self.assertFalse(bad.is_valid())
        self.assertIn('first_name', bad.errors)
        good = UserRegisterForm({**base, 'first_name': 'علی', 'last_name': 'رضایی'})
        self.assertTrue(good.is_valid(), good.errors)

    def test_persian_password_rejected(self):
        from accounts.forms import UserRegisterForm
        form = UserRegisterForm({'first_name': 'علی', 'last_name': 'رضایی', 'phone_number': '09125550001',
                                 'password1': 'رمزعبور12345', 'password2': 'رمزعبور12345'})
        self.assertFalse(form.is_valid())
        self.assertIn('password1', form.errors)

    def test_store_requires_hours_or_24h(self):
        """DM-039: every one of the 7 days must declare CLOSED, OPEN_24H or REGULAR hours.

        The legacy single opening/closing/works_24h fields were replaced by the weekly schedule.
        """
        from stores.forms import StoreRegisterForm
        category = StoreCategory.objects.create(name='صنف قانون ساعت', slug='hours-rule-category')
        data = {'name': 'بهار مارکت', 'slug': 'hours-rule-market', 'neighborhood': 'گلشهر',
                'address': 'تهران، گلشهر، خیابان اول، پلاک ۳', 'phone_number': '02112345678',
                'min_order_amount': '0', 'delivery_mode': 'free',
                'categories': [str(category.pk)], 'primary_category': str(category.pk),
                'latitude': '35.700000', 'longitude': '51.340000'}

        def with_days(**fields):
            return {**data, **{f'weekly_{day}_{name}': value
                               for day in range(7) for name, value in fields.items()}}

        # بدون وضعیت هیچ روزی → نامعتبر
        missing = StoreRegisterForm(data)
        self.assertFalse(missing.is_valid())
        self.assertIn('weekly_0_status', missing.errors)
        # هر هفت روز ۲۴ ساعته → معتبر
        form = StoreRegisterForm(with_days(status='OPEN_24H'))
        self.assertTrue(form.is_valid(), form.errors)
        # هر هفت روز با ساعت کاری ۰۸:۰۰ تا ۲۲:۰۰ → معتبر
        form = StoreRegisterForm(with_days(status='REGULAR', opening_time='08:00', closing_time='22:00'))
        self.assertTrue(form.is_valid(), form.errors)
        # روز عادی بدون ساعت → نامعتبر
        form = StoreRegisterForm(with_days(status='REGULAR'))
        self.assertFalse(form.is_valid())


class JalaliTagTests(BaseCase):
    def test_known_dates(self):
        import datetime
        from common.jalali import format_jalali
        self.assertEqual(format_jalali(datetime.date(2025, 3, 21)), '۱۴۰۴/۰۱/۰۱')
        self.assertEqual(format_jalali(datetime.date(2026, 10, 30)), '۱۴۰۵/۰۸/۰۸')


class AdminUserTests(BaseCase):
    def test_superuser_cannot_demote_self_in_admin(self):
        su = User.objects.create_superuser('09120000004', password='pass12345!')
        self.client.force_login(su)
        resp = self.client.get(reverse('admin:accounts_user_change', args=[su.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertIn('is_superuser', resp.context['adminform'].readonly_fields)


class ProfileAddressTests(BaseCase):
    PAYLOAD = {
        'add_address_submit': '1', 'title': 'منزل', 'full_name': 'سارا احمدی',
        'phone_number': '09120001111', 'province': 'تهران', 'city': 'تهران',
        'address': 'خیابان آزادی، پلاک ۵', 'postal_code': '', 'is_default': 'on',
    }

    def test_postal_code_is_optional(self):
        from accounts.models import UserAddress
        self.client.force_login(self.buyer)
        resp = self.client.post(reverse('accounts:profile'), self.PAYLOAD)
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(UserAddress.objects.get().postal_code, '')

    def test_short_postal_code_shows_error_and_reopens_modal(self):
        from accounts.models import UserAddress
        self.client.force_login(self.buyer)
        resp = self.client.post(reverse('accounts:profile'), {**self.PAYLOAD, 'postal_code': '12345'})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(UserAddress.objects.count(), 0)
        self.assertEqual(resp.context['open_modal'], 'addAddressModal')
        self.assertIn('postal_code', resp.context['address_form'].errors)
        self.assertContains(resp, 'کد پستی باید دقیقاً ۱۰ رقم باشد')

    def test_valid_postal_code_saved_with_persian_digits(self):
        from accounts.models import UserAddress
        self.client.force_login(self.buyer)
        self.client.post(reverse('accounts:profile'), {**self.PAYLOAD, 'postal_code': '۱۲۳۴۵۶۷۸۹۰'})
        self.assertEqual(UserAddress.objects.get().postal_code, '1234567890')

    def test_edit_address_error_reopens_its_modal(self):
        from accounts.models import UserAddress
        addr = UserAddress.objects.create(
            user=self.buyer, title='منزل', full_name='سارا احمدی', phone_number='09120001111',
            province='تهران', city='تهران', address='خیابان آزادی پلاک ۵', postal_code='',
        )
        self.client.force_login(self.buyer)
        data = {**self.PAYLOAD, 'postal_code': '123'}
        data.pop('add_address_submit')
        data.update({'edit_address_submit': '1', 'address_id': addr.id})
        resp = self.client.post(reverse('accounts:profile'), data)
        self.assertEqual(resp.context['open_modal'], f'editAddressModal{addr.id}')
        self.assertContains(resp, 'کد پستی باید دقیقاً ۱۰ رقم باشد')

    def test_profile_has_back_button_and_button_order(self):
        self.client.force_login(self.buyer)
        html = self.client.get(reverse('accounts:profile')).content.decode()
        self.assertIn('بازگشت به لیست فروشگاه‌ها', html)
        self.assertLess(html.index('ویرایش اطلاعات شخصی'), html.index('ثبت نام فروشگاه من'))


class StorePageButtonTests(BaseCase):
    def test_store_detail_has_yellow_back_button(self):
        html = self.client.get(reverse('stores:store_detail', args=[self.store.slug])).content.decode()
        self.assertIn('class="fm-back"', html)
        self.assertNotIn('btn-warning', html)
        self.assertIn('بازگشت به لیست فروشگاه‌ها', html)

    def test_dashboard_buttons_under_title(self):
        self.client.force_login(self.owner)
        html = self.client.get(reverse('stores:vendor_dashboard')).content.decode()
        title = html.index('پنل مدیریت فروشگاه')
        orders = html.index('مدیریت سفارش‌ها', title)   # از بعد از عنوان (کامنت CSS بالای صفحه نادیده گرفته شود)
        edit = html.index('ویرایش اطلاعات و ساعت کاری فروشگاه', title)
        products = html.index('محصولات فروشگاه', title)
        self.assertTrue(title < orders < edit < products)

    def _register_payload(self, **overrides):
        category = StoreCategory.objects.create(
            name='صنف ثبت فروشگاه',
            slug=f'register-store-category-{StoreCategory.objects.count()}',
        )
        data = {
            'name': 'بهار مارکت',
            'slug': 'bahar-market',
            'neighborhood': 'گلشهر',
            'address': 'تهران، گلشهر، خیابان اول، پلاک ۳',
            'phone_number': '02112345678',
            'min_order_amount': '0',
            'delivery_mode': 'free',
            'categories': [str(category.pk)],
            'primary_category': str(category.pk),
        }
        for day in range(7):
            data[f'weekly_{day}_status'] = 'CLOSED'
        data.update(overrides)
        return data

    def test_store_registration_requires_location(self):
        from stores.forms import StoreRegisterForm

        form = StoreRegisterForm(self._register_payload(latitude='', longitude=''))
        self.assertFalse(form.is_valid())
        self.assertIn('latitude', form.errors)

    def test_register_page_requires_location_before_creating_store(self):
        newbie = User.objects.create_user('09129990000', password='pass12345!')
        self.client.force_login(newbie)
        resp = self.client.get(reverse('stores:store_register'))
        self.assertContains(resp, 'ثبت موقعیت مکانی فروشگاه')
        self.assertContains(resp, 'تشخیص خودکار موقعیت من')

        payload = self._register_payload(latitude='', longitude='')
        resp = self.client.post(reverse('stores:store_register'), payload)
        self.assertEqual(resp.status_code, 200)
        self.assertIn('latitude', resp.context['form'].errors)
        self.assertFalse(Store.objects.filter(slug='bahar-market').exists())

        payload.update({'latitude': '35.700000', 'longitude': '51.340000'})
        resp = self.client.post(reverse('stores:store_register'), payload)
        self.assertEqual(resp.status_code, 302)
        store = Store.objects.get(slug='bahar-market')
        self.assertEqual(store.latitude, Decimal('35.700000'))
        self.assertEqual(store.longitude, Decimal('51.340000'))

    def test_edit_page_renders(self):
        self.client.force_login(self.owner)
        resp = self.client.get(reverse('stores:store_edit'))
        self.assertContains(resp, 'ثبت موقعیت مکانی فروشگاه')


class ProfileEditMobileTests(BaseCase):
    """شماره موبایل شناسه ثابت حساب است و از فرم پروفایل تغییر نمی‌کند."""

    def _browser_post(self, **extra):
        data = {'edit_profile_submit': '1', 'first_name': 'علی', 'last_name': 'رضایی', 'email': ''}
        data.update(extra)
        return self.client.post(reverse('accounts:profile'), data)

    def test_mobile_survives_profile_edit(self):
        self.client.force_login(self.buyer)
        resp = self._browser_post()
        self.assertEqual(resp.status_code, 302)
        self.buyer.refresh_from_db()
        self.assertEqual(self.buyer.mobile, '+989120000001')
        self.assertEqual(self.buyer.username, '09120000001')
        self.assertEqual(self.buyer.first_name, 'علی')

    def test_two_users_can_edit_profile_without_changing_mobile(self):
        original_mobiles = {
            self.buyer.pk: self.buyer.mobile,
            self.other.pk: self.other.mobile,
        }
        for user in (self.buyer, self.other):
            self.client.force_login(user)
            self.assertEqual(self._browser_post().status_code, 302)

        for user_id, mobile in original_mobiles.items():
            self.assertEqual(User.objects.get(pk=user_id).mobile, mobile)

    def test_forged_username_is_ignored(self):
        self.client.force_login(self.buyer)
        self._browser_post(username='hacker')
        self.buyer.refresh_from_db()
        self.assertEqual(self.buyer.mobile, '+989120000001')
        self.assertEqual(self.buyer.username, '09120000001')

    def test_superuser_keeps_mobile_and_flags(self):
        su = User.objects.create_superuser('09120000005', password='pass12345!')
        self.client.force_login(su)
        self.assertEqual(self._browser_post().status_code, 302)
        su.refresh_from_db()
        self.assertEqual(su.mobile, '+989120000005')
        self.assertTrue(su.is_staff)
        self.assertTrue(su.is_superuser)


class PageLayoutTests(BaseCase):
    BACK = 'btn btn-warning text-dark fw-semibold px-3 rounded-pill shadow-sm'

    def test_profile_header_matches_dashboard(self):
        self.client.force_login(self.owner)
        profile = self.client.get(reverse('accounts:profile')).content.decode()
        dash = self.client.get(reverse('stores:vendor_dashboard')).content.decode()
        self.assertNotIn('margin-top: 70px', profile)
        self.assertIn('container my-4', profile)
        # هر دو صفحه لینک بازگشتِ فلشی یکسان دارند
        self.assertIn('class="fm-back"', profile)
        self.assertIn('class="fm-back"', dash)
        self.assertIn('بازگشت به لیست فروشگاه‌ها', profile)

    def test_store_register_has_cancel_and_hours_selects(self):
        self.client.force_login(User.objects.create_user('09128880000', password='pass12345!'))
        html = self.client.get(reverse('stores:store_register')).content.decode()
        self.assertIn('انصراف', html)
        # DM-039: the single opening/closing picker was replaced by a per-day weekly schedule
        self.assertIn('id="weekly-hours-section"', html)
        self.assertIn('id="weekly-copy-button"', html)
        for day in range(7):
            self.assertIn(f'id="id_weekly_{day}_status"', html)
            self.assertIn(f'name="weekly_{day}_opening_time"', html)
            self.assertIn(f'name="weekly_{day}_closing_time"', html)

    def test_store_edit_buttons_same_size(self):
        self.client.force_login(self.owner)
        html = self.client.get(reverse('stores:store_edit')).content.decode()
        self.assertIn('grid-template-columns: 1fr 1fr', html)   # دو ستون هم‌اندازه
        self.assertIn('btn btn-warning fw-bold rounded-pill px-4 shadow-sm', html)


class DashboardTests(BaseCase):
    def test_product_status_badges(self):
        Product.objects.create(store=self.store, name='مخفی', price=5, stock=1, is_active=False)
        self.client.force_login(self.owner)
        html = self.client.get(reverse('stores:vendor_dashboard')).content.decode()
        self.assertIn('فعال — نمایش در سایت', html)
        self.assertIn('غیرفعال — برای مشتری نمایش داده نمی‌شود', html)

    def test_orders_counter_drops_after_shipping(self):
        order, vo = self.make_order()
        finalize_payment(order)
        self.client.force_login(self.owner)
        url = reverse('stores:vendor_dashboard')
        self.assertEqual(self.client.get(url).context['orders_count'], 1)
        vo.refresh_from_db()
        self.assertEqual(self.client.get(url).context['orders_count'], 1)     # در حال بررسی: هنوز در انتظار اقدام
        vo.change_status('processing')
        self.assertEqual(self.client.get(url).context['orders_count'], 1)     # در حال آماده‌سازی: همچنان
        vo.refresh_from_db(); vo.change_status('shipped')
        self.assertEqual(self.client.get(url).context['orders_count'], 0)     # ارسال شد ← کم می‌شود


class ClosedStoreNoticeTests(BaseCase):
    def _close_by_hours(self):
        import datetime
        from django.utils import timezone
        now = timezone.localtime()
        start = (now + datetime.timedelta(hours=2)).time().replace(second=0, microsecond=0)
        end = (now + datetime.timedelta(hours=3)).time().replace(second=0, microsecond=0)
        Store.objects.filter(pk=self.store.pk).update(opening_time=start, closing_time=end)

    def test_outside_hours_shows_notice_but_keeps_add_to_cart(self):
        self._close_by_hours()
        html = self.client.get(reverse('stores:product_detail', args=[self.product.id])).content.decode()
        self.assertIn('الان بسته است', html)
        self.assertIn('add-to-cart-form', html)

    def test_manual_close_hides_add_to_cart_everywhere(self):
        Store.objects.filter(pk=self.store.pk).update(is_open=False)
        html = self.client.get(reverse('stores:product_detail', args=[self.product.id])).content.decode()
        self.assertIn('فعلاً سفارش نمی‌پذیرد', html)
        self.assertNotIn('class="add-to-cart-form', html)
        html = self.client.get(reverse('stores:store_detail', args=[self.store.slug])).content.decode()
        self.assertIn('فروشگاه سفارش نمی‌پذیرد', html)
        self.assertNotIn('class="add-to-cart-form', html)

    def test_search_results_badge(self):
        Store.objects.filter(pk=self.store.pk).update(is_open=False)
        html = self.client.get(reverse('stores:store_list'), {'q': 'شیر'}).content.decode()
        self.assertIn('فروشگاه فعلاً سفارش نمی‌پذیرد', html)


class CartBadgeTests(BaseCase):
    def test_badge_counts_items_not_units(self):
        p2 = Product.objects.create(store=self.store, name='نان', price=500, stock=9, is_active=True)
        ajax = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}
        r = self.client.post(reverse('cart:cart_add', args=[self.product.id]), {'quantity': 3}, **ajax)
        self.assertEqual(r.json()['cart_count'], 1)
        r = self.client.post(reverse('cart:cart_add', args=[self.product.id]), {'quantity': 1}, **ajax)
        self.assertEqual(r.json()['cart_count'], 1)           # همان قلم
        r = self.client.post(reverse('cart:cart_add', args=[p2.id]), {'quantity': 1}, **ajax)
        self.assertEqual(r.json()['cart_count'], 2)
        self.assertEqual(self.client.get(reverse('cart:cart_count')).json()['count'], 2)

    def test_only_one_add_to_cart_handler_per_page(self):
        # دو هندلر روی یک فرم = دو درخواست همزمان و شمارنده‌ی ناپایدار
        for name, args in (('stores:store_detail', [self.store.slug]), ('stores:product_detail', [self.product.id])):
            html = self.client.get(reverse(name, args=args)).content.decode()
            self.assertEqual(html.count("querySelectorAll('.add-to-cart-form')"), 1, name)


class OrderListCleanupTests(BaseCase):
    def _checkout(self):
        self.client.post(reverse('cart:cart_add', args=[self.product.id]), {'quantity': 1})
        return self.client.post(reverse('orders:order_create'), {
            'saved_address': '', 'first_name': 'علی', 'last_name': 'رضایی',
            'phone_number': '09121234567', 'address': 'تهران، خیابان ولیعصر، پلاک ۱۲',
        })

    def test_new_checkout_supersedes_old_unpaid_order(self):
        self.client.force_login(self.buyer)
        self._checkout()
        first = Order.objects.get()
        self._checkout()
        self.assertEqual(Order.objects.count(), 2)
        previous_vendor_order = first.vendor_orders.get()
        self.assertEqual(previous_vendor_order.status, 'cancelled')
        self.assertEqual(
            list(previous_vendor_order.status_logs.values_list(
                'from_status', 'to_status'
            )),
            [('pending', 'cancelled')],
        )
        self.assertEqual(
            previous_vendor_order.status_logs.get().changed_by,
            self.buyer,
        )
        orders = list(self.client.get(reverse('orders:my_orders')).context['orders'])
        self.assertNotIn(first, orders)            # لغوشده‌ی پرداخت‌نشده نمایش داده نمی‌شود
        self.assertEqual(len(orders), 1)

    def test_paid_cancelled_order_still_listed_without_pay_button(self):
        order, vo = self.make_order()
        finalize_payment(order)
        vo.refresh_from_db()
        vo.change_status('cancelled')
        self.client.force_login(self.buyer)
        resp = self.client.get(reverse('orders:my_orders'))
        self.assertIn(order, list(resp.context['orders']))
        self.assertNotContains(resp, 'ادامه پرداخت')


class LocationBase(BaseCase):
    """سه فروشگاه: نزدیک، دور، و بدون موقعیت. نقطه‌ی مشتری: میدان آزادی تهران."""
    HOME = {'lat': '35.699700', 'lng': '51.338000'}

    def make_store(self, name, lat=None, lng=None, **extra):
        owner = User.objects.create_user(f'0913{Store.objects.count():07d}', password='pass12345!')
        vendor = Vendor.objects.create(user=owner, name=owner.mobile)
        store = Store.objects.create(
            vendor=vendor, name=name, slug=f'slug-{Store.objects.count()}', neighborhood='م',
            address='آدرس', phone_number='021', is_active=True, latitude=lat, longitude=lng, **extra,
        )
        StoreMembership.objects.create(
            store=store, user=owner, role=StoreMembership.Role.OWNER,
        )
        return store

    def setUp(self):
        super().setUp()
        self.near = self.make_store('نزدیک', '35.701000', '51.341000')    # حدود ۳۰۰ متر
        self.far = self.make_store('دور', '35.800000', '51.500000')       # حدود ۱۷ کیلومتر
        self.nocoord = self.make_store('بدون‌موقعیت')

    def choose_home(self):
        return self.client.post(reverse('stores:set_location'), {**self.HOME, 'source': 'map', 'next': '/'})

    def names(self, resp):
        return [s.name for s in resp.context['stores']]


class NearestSortTests(LocationBase):
    def test_no_location_keeps_original_behaviour(self):
        resp = self.client.get(reverse('stores:store_list'))
        self.assertIsNone(resp.context['active_location'])
        self.assertTrue(all(s.distance_text == '' for s in resp.context['stores']))

    def test_nearest_first_and_no_coords_last(self):
        self.choose_home()
        resp = self.client.get(reverse('stores:store_list'))
        names = self.names(resp)
        self.assertLess(names.index('نزدیک'), names.index('دور'))
        self.assertLess(names.index('دور'), names.index('بدون‌موقعیت'))
        near = [s for s in resp.context['stores'] if s.name == 'نزدیک'][0]
        self.assertTrue(near.distance_text.endswith('متر'), near.distance_text)
        self.assertContains(resp, 'نقطه‌ی انتخابی روی نقشه')

    def test_open_stores_come_before_closer_closed_ones(self):
        Store.objects.filter(pk=self.near.pk).update(is_open=False)
        self.choose_home()
        names = self.names(self.client.get(reverse('stores:store_list')))
        self.assertLess(names.index('دور'), names.index('نزدیک'))

    def test_radius_filter(self):
        self.choose_home()
        resp = self.client.get(reverse('stores:store_list'), {'r': '2'})
        self.assertEqual(self.names(resp), ['نزدیک'])
        resp = self.client.get(reverse('stores:store_list'), {'r': 'abc'})   # نامعتبر = بدون فیلتر
        self.assertEqual(len(resp.context['stores']), 4)                     # فروشگاه پایه + سه فروشگاه همین تست


class SetLocationTests(LocationBase):
    def test_rejects_outside_iran_and_garbage(self):
        for data in ({'lat': '48.85', 'lng': '2.35'}, {'lat': 'x', 'lng': 'y'}, {'lat': 'nan', 'lng': '51'}, {}):
            self.client.post(reverse('stores:set_location'), data)
            self.assertNotIn('active_location', self.client.session)

    def test_address_with_coordinates(self):
        from accounts.models import UserAddress
        addr = UserAddress.objects.create(
            user=self.buyer, title='منزل', full_name='سارا احمدی', phone_number='09120001111',
            province='تهران', city='تهران', address='خیابان آزادی پلاک ۵', latitude='35.699700', longitude='51.338000',
        )
        self.client.force_login(self.buyer)
        self.client.post(reverse('stores:set_location'), {'address_id': addr.pk})
        self.assertEqual(self.client.session['active_location']['label'], 'منزل')

    def test_address_without_coordinates_rejected(self):
        from accounts.models import UserAddress
        addr = UserAddress.objects.create(
            user=self.buyer, title='کار', full_name='سارا احمدی', phone_number='09120001111',
            province='تهران', city='تهران', address='خیابان آزادی پلاک ۵',
        )
        self.client.force_login(self.buyer)
        self.client.post(reverse('stores:set_location'), {'address_id': addr.pk})
        self.assertNotIn('active_location', self.client.session)

    def test_cannot_use_someone_elses_address(self):
        from accounts.models import UserAddress
        addr = UserAddress.objects.create(
            user=self.other, title='خصوصی', full_name='ا ب', phone_number='09120001111',
            province='تهران', city='تهران', address='خیابان آزادی پلاک ۵', latitude='35.7', longitude='51.3',
        )
        self.client.force_login(self.buyer)
        resp = self.client.post(reverse('stores:set_location'), {'address_id': addr.pk})
        self.assertEqual(resp.status_code, 404)
        self.assertNotIn('active_location', self.client.session)

    def test_guest_cannot_use_address_id(self):
        self.client.post(reverse('stores:set_location'), {'address_id': '1'})
        self.assertNotIn('active_location', self.client.session)

    def test_default_address_is_fallback(self):
        from accounts.models import UserAddress
        UserAddress.objects.create(
            user=self.buyer, title='منزل', full_name='سارا احمدی', phone_number='09120001111',
            province='تهران', city='تهران', address='خیابان آزادی پلاک ۵',
            latitude='35.699700', longitude='51.338000', is_default=True,
        )
        self.client.force_login(self.buyer)
        resp = self.client.get(reverse('stores:store_list'))
        self.assertEqual(resp.context['active_location']['label'], 'منزل')
        self.assertEqual(self.names(resp)[0], 'نزدیک')

    def test_clear_location(self):
        self.choose_home()
        self.client.post(reverse('stores:clear_location'), {'next': '/'})
        self.assertNotIn('active_location', self.client.session)

    def test_next_is_not_open_redirect(self):
        resp = self.client.post(reverse('stores:set_location'), {**self.HOME, 'next': 'https://evil.example/'})
        self.assertNotIn('evil.example', resp.url)

    def test_set_location_requires_post(self):
        self.assertEqual(self.client.get(reverse('stores:set_location')).status_code, 405)


class NearbyApiTests(LocationBase):
    def test_rows_sorted_with_distance_and_skip_no_coords(self):
        self.choose_home()
        data = self.client.get(reverse('stores:nearby_json')).json()
        names = [s['name'] for s in data['stores']]
        self.assertEqual(names[:2], ['نزدیک', 'دور'])
        self.assertNotIn('بدون‌موقعیت', names)
        row = data['stores'][0]
        for key in ('id', 'lat', 'lng', 'open', 'hours', 'distance_km', 'distance_text', 'url'):
            self.assertIn(key, row)
        self.assertLess(row['distance_km'], 1)
        self.assertEqual(data['center']['label'], 'نقطه‌ی انتخابی روی نقشه')

    def test_without_location_has_null_distance(self):
        data = self.client.get(reverse('stores:nearby_json')).json()
        self.assertIsNone(data['center'])
        self.assertTrue(all(s['distance_km'] is None for s in data['stores']))

    def test_explicit_lat_lng_and_radius(self):
        data = self.client.get(reverse('stores:nearby_json'), {'lat': '35.6997', 'lng': '51.338', 'r': '2'}).json()
        self.assertEqual([s['name'] for s in data['stores']], ['نزدیک'])

    def test_bounding_box(self):
        box = {'south': '35.69', 'north': '35.71', 'west': '51.33', 'east': '51.35'}
        data = self.client.get(reverse('stores:nearby_json'), box).json()
        self.assertEqual([s['name'] for s in data['stores']], ['نزدیک'])

    def test_bad_params_are_400(self):
        self.assertEqual(self.client.get(reverse('stores:nearby_json'), {'south': '1'}).status_code, 400)
        self.assertEqual(self.client.get(reverse('stores:nearby_json'), {'lat': 'x', 'lng': '1'}).status_code, 400)

    def test_inactive_stores_not_listed(self):
        Store.objects.filter(pk=self.near.pk).update(is_active=False)
        names = [s['name'] for s in self.client.get(reverse('stores:nearby_json')).json()['stores']]
        self.assertNotIn('نزدیک', names)


class MapPageTests(LocationBase):
    def test_map_page_and_tabs(self):
        self.choose_home()
        resp = self.client.get(reverse('stores:store_map'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'id="store-map"')
        self.assertContains(resp, 'id="map-config"')
        self.assertEqual(resp.context['map_config']['center']['lat'], 35.6997)
        self.assertContains(resp, 'نقشه‌ی فروشگاه‌ها')

    def test_list_page_has_location_bar_and_modal(self):
        html = self.client.get(reverse('stores:store_list')).content.decode()
        self.assertIn('انتخاب موقعیت', html)
        self.assertIn('id="locationModal"', html)
        self.assertIn('مثلاً برای سفارش به نشانی شخص دیگر', html)

    def test_picker_lists_addresses_with_and_without_coordinates(self):
        from accounts.models import UserAddress
        base = dict(user=self.buyer, full_name='سارا احمدی', phone_number='09120001111',
                    province='تهران', city='تهران', address='خیابان آزادی پلاک ۵')
        UserAddress.objects.create(title='منزل', latitude='35.7', longitude='51.3', **base)
        UserAddress.objects.create(title='محل‌کار', **base)
        self.client.force_login(self.buyer)
        html = self.client.get(reverse('stores:store_list')).content.decode()
        self.assertIn('name="address_id"', html)
        self.assertIn('این آدرس موقعیت روی نقشه ندارد', html)


class AddressCoordinatesTests(BaseCase):
    PAYLOAD = {
        'add_address_submit': '1', 'title': 'منزل', 'full_name': 'سارا احمدی',
        'phone_number': '09120001111', 'province': 'تهران', 'city': 'تهران',
        'address': 'خیابان آزادی، پلاک ۵', 'postal_code': '', 'is_default': 'on',
    }

    def _post(self, **extra):
        self.client.force_login(self.buyer)
        return self.client.post(reverse('accounts:profile'), {**self.PAYLOAD, **extra})

    def test_coordinates_are_optional(self):
        from accounts.models import UserAddress
        self.assertEqual(self._post().status_code, 302)
        self.assertIsNone(UserAddress.objects.get().latitude)

    def test_coordinates_saved(self):
        from accounts.models import UserAddress
        self.assertEqual(self._post(latitude='35.699700', longitude='51.338000').status_code, 302)
        addr = UserAddress.objects.get()
        self.assertEqual((float(addr.latitude), float(addr.longitude)), (35.6997, 51.338))

    def test_half_coordinates_rejected_and_modal_reopened(self):
        from accounts.models import UserAddress
        resp = self._post(latitude='35.699700', longitude='')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(UserAddress.objects.count(), 0)
        self.assertEqual(resp.context['open_modal'], 'addAddressModal')
        self.assertContains(resp, 'موقعیت ناقص است')

    def test_outside_iran_rejected(self):
        from accounts.models import UserAddress
        resp = self._post(latitude='48.85', longitude='2.35')
        self.assertEqual(UserAddress.objects.count(), 0)
        self.assertContains(resp, 'خارج از محدوده‌ی ایران')

    def test_profile_has_map_component_and_badge(self):
        from accounts.models import UserAddress
        UserAddress.objects.create(
            user=self.buyer, title='منزل', full_name='سارا احمدی', phone_number='09120001111',
            province='تهران', city='تهران', address='خیابان آزادی پلاک ۵', latitude='35.7', longitude='51.3',
        )
        self.client.force_login(self.buyer)
        html = self.client.get(reverse('accounts:profile')).content.decode()
        self.assertIn('fm-geo-field', html)
        self.assertIn('موقعیت روی نقشه ثبت شده', html)


# ======================= مرحله‌ی ۳: شعاع ارسال و هزینه‌ی پیک =======================
import re
from decimal import Decimal

from common.geo import haversine_km
from common.jalali import to_persian_digits
from stores.delivery import compute_delivery, round_up


def _store(**kw):
    """فروشگاه ذخیره‌نشده برای تست محاسبه (مبدأ: ۳٫۲ کیلومتر شمال میدان آزادی)."""
    defaults = dict(latitude=Decimal('35.700000'), longitude=Decimal('51.340000'),
                    delivery_mode='paid', delivery_base_fee=Decimal(0), delivery_fee_per_km=Decimal(0))
    defaults.update(kw)
    return Store(**defaults)


DEST = (35.728800, 51.340000)   # ≈ ۳٫۲ کیلومتر از فروشگاه
DIST = haversine_km(35.7, 51.34, *DEST)


class DeliveryCalcTests(TestCase):
    def test_free_store(self):
        calc = compute_delivery(_store(delivery_mode='free'), 1000, DEST)
        self.assertEqual(calc['fee'], 0)
        self.assertFalse(calc['out_of_range'])

    def test_free_mode_ignores_leftover_fees(self):
        store = _store(delivery_mode='free', delivery_base_fee=Decimal(9000), delivery_fee_per_km=Decimal(3000))
        self.assertEqual(compute_delivery(store, 1000, DEST)['fee'], 0)
        self.assertFalse(compute_delivery(store, 1000, None)['needs_location'])

    def test_paid_mode_without_threshold_is_never_free(self):
        store = _store(delivery_base_fee=Decimal(8000))
        self.assertEqual(compute_delivery(store, 10 ** 9, DEST)['fee'], 8000)
        self.assertFalse(compute_delivery(store, 10 ** 9, DEST)['free'])

    def test_base_fee_only_ignores_distance(self):
        calc = compute_delivery(_store(delivery_base_fee=Decimal(8000)), 1000, DEST)
        self.assertEqual(calc['fee'], 8000)

    def test_per_km_fee_rounded_up_to_500(self):
        store = _store(delivery_base_fee=Decimal(10000), delivery_fee_per_km=Decimal(2000))
        calc = compute_delivery(store, 1000, DEST)
        expected = round_up(Decimal(10000) + Decimal(2000) * Decimal(str(round(DIST, 2))))
        self.assertEqual(calc['fee'], expected)
        self.assertEqual(calc['fee'] % 500, 0)
        self.assertTrue(16000 <= calc['fee'] <= 17000)

    def test_free_delivery_threshold(self):
        store = _store(delivery_base_fee=Decimal(10000), free_delivery_threshold=Decimal(50000))
        self.assertEqual(compute_delivery(store, 49999, DEST)['fee'], 10000)
        calc = compute_delivery(store, 50000, DEST)
        self.assertEqual(calc['fee'], 0)
        self.assertTrue(calc['free'])

    def test_radius(self):
        self.assertTrue(compute_delivery(_store(delivery_radius_km=Decimal('3.0')), 1, DEST)['out_of_range'])
        self.assertFalse(compute_delivery(_store(delivery_radius_km=Decimal('5.0')), 1, DEST)['out_of_range'])

    def test_needs_location_only_when_distance_matters(self):
        self.assertTrue(compute_delivery(_store(delivery_fee_per_km=Decimal(1000)), 1, None)['needs_location'])
        self.assertTrue(compute_delivery(_store(delivery_radius_km=Decimal('3.0')), 1, None)['needs_location'])
        self.assertFalse(compute_delivery(_store(delivery_base_fee=Decimal(5000)), 1, None)['needs_location'])
        no_coords = _store(latitude=None, longitude=None, delivery_radius_km=Decimal('3.0'))
        self.assertFalse(compute_delivery(no_coords, 1, None)['needs_location'])

    def test_far_warning(self):
        far_dest = (35.80, 51.34)     # ≈ ۱۱ کیلومتر
        self.assertTrue(compute_delivery(_store(), 1, far_dest)['far'])
        self.assertFalse(compute_delivery(_store(), 1, DEST)['far'])
        self.assertFalse(compute_delivery(_store(delivery_radius_km=Decimal('3.0')), 1, far_dest)['far'])

    def test_unknown_point_uses_base_only(self):
        store = _store(delivery_base_fee=Decimal(10000), delivery_fee_per_km=Decimal(2000))
        calc = compute_delivery(store, 1, None)
        self.assertEqual(calc['fee'], 10000)
        self.assertIsNone(calc['distance_km'])


class CheckoutDeliveryBase(BaseCase):
    def setUp(self):
        super().setUp()
        Store.objects.filter(pk=self.store.pk).update(
            latitude=Decimal('35.700000'), longitude=Decimal('51.340000'),
            delivery_mode='paid', delivery_base_fee=Decimal(10000), delivery_fee_per_km=Decimal(2000),
            delivery_radius_km=Decimal('5.0'),
        )
        from accounts.models import UserAddress
        self.home = UserAddress.objects.create(
            user=self.buyer, title='منزل', full_name='سارا احمدی', phone_number='09120001111',
            province='تهران', city='تهران', address='خیابان آزادی پلاک ۵',
            latitude='35.728800', longitude='51.340000', is_default=True,
        )
        self.expected_fee = round_up(Decimal(10000) + Decimal(2000) * Decimal(str(round(DIST, 2))))
        self.client.force_login(self.buyer)
        self.client.post(reverse('cart:cart_add', args=[self.product.id]), {'quantity': 1})

    def checkout(self, **data):
        return self.client.post(reverse('orders:order_create'), data)

    def add_second_store(self, lat='35.710000', lng='51.340000', **fields):
        owner = User.objects.create_user('09135550000', password='pass12345!')
        vendor = Vendor.objects.create(user=owner, name=owner.mobile)
        store2 = Store.objects.create(
            vendor=vendor, name='دوم', slug='second', neighborhood='م', address='آدرس',
            phone_number='021', is_active=True, latitude=lat, longitude=lng, **fields,
        )
        StoreMembership.objects.create(
            store=store2, user=owner, role=StoreMembership.Role.OWNER,
        )
        p2 = Product.objects.create(store=store2, name='نان', price=500, stock=9, is_active=True)
        self.client.post(reverse('cart:cart_add', args=[p2.id]), {'quantity': 1})
        return store2


class CheckoutFeeTests(CheckoutDeliveryBase):
    def test_fee_distance_and_totals_saved(self):
        resp = self.checkout(saved_address=self.home.pk)
        self.assertEqual(resp.status_code, 302)
        order = Order.objects.get()
        vo = order.vendor_orders.get()
        self.assertEqual(vo.delivery_fee, self.expected_fee)
        self.assertAlmostEqual(float(vo.delivery_distance_km), DIST, places=1)
        self.assertEqual(float(order.latitude), 35.7288)
        self.assertEqual(order.get_items_cost(), 1000)
        self.assertEqual(order.get_total_cost(), 1000 + self.expected_fee)
        self.assertEqual(order.get_delivery_cost(), self.expected_fee)

    def test_payment_page_shows_total_with_delivery(self):
        self.checkout(saved_address=self.home.pk)
        order = Order.objects.get()
        with self.settings(PAYMENT_SIMULATION=True):
            html = self.client.get(reverse('orders:simulate_payment', args=[order.id])).content.decode()
        self.assertIn(fm(1000 + self.expected_fee), html)
        self.assertIn('هزینه‌ی ارسال', html)

    def test_free_delivery_threshold_applies(self):
        Store.objects.filter(pk=self.store.pk).update(free_delivery_threshold=Decimal(500))
        self.checkout(saved_address=self.home.pk)
        self.assertEqual(Order.objects.get().vendor_orders.get().delivery_fee, 0)

    def test_get_shows_estimate_for_default_address(self):
        resp = self.client.get(reverse('orders:order_create'))
        group = resp.context['groups'][0]
        self.assertEqual(group['calc']['fee'], self.expected_fee)
        self.assertEqual(resp.context['point_label'], 'منزل')
        self.assertEqual(resp.context['payable_total'], 1000 + self.expected_fee)

    def test_fee_is_frozen_after_store_changes_prices(self):
        self.checkout(saved_address=self.home.pk)
        Store.objects.filter(pk=self.store.pk).update(delivery_base_fee=Decimal(99000))
        self.assertEqual(Order.objects.get().get_total_cost(), 1000 + self.expected_fee)


class CheckoutRangeTests(CheckoutDeliveryBase):
    def test_out_of_range_blocks_without_ack(self):
        Store.objects.filter(pk=self.store.pk).update(delivery_radius_km=Decimal('2.0'))
        resp = self.checkout(saved_address=self.home.pk)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Order.objects.count(), 0)
        self.assertContains(resp, 'به این آدرس ارسال نمی‌کند')

    def test_out_of_range_only_store_removed_leaves_nothing(self):
        Store.objects.filter(pk=self.store.pk).update(delivery_radius_km=Decimal('2.0'))
        resp = self.checkout(saved_address=self.home.pk, **{f'range_{self.store.id}': 'remove'})
        self.assertEqual(Order.objects.count(), 0)
        self.assertContains(resp, 'همه‌ی کالاها از سفارش حذف شدند')

    def test_out_of_range_store_removed_other_store_ordered(self):
        Store.objects.filter(pk=self.store.pk).update(delivery_radius_km=Decimal('2.0'))
        store2 = self.add_second_store()
        resp = self.checkout(saved_address=self.home.pk, **{f'range_{self.store.id}': 'remove'})
        self.assertEqual(resp.status_code, 302)
        order = Order.objects.get()
        self.assertEqual([v.store for v in order.vendor_orders.all()], [store2])
        self.assertEqual(self.client.session['cart'].get(str(self.product.id), {}).get('quantity'), 1)  # در سبد می‌ماند

    def test_far_warning_is_shown_not_blocking(self):
        Store.objects.filter(pk=self.store.pk).update(delivery_radius_km=None)
        Store.objects.filter(pk=self.store.pk).update(latitude=Decimal('35.800000'))   # ≈ ۸ کیلومتر
        resp = self.client.get(reverse('orders:order_create'))
        self.assertContains(resp, 'فاصله‌ی این فروشگاه تا مقصد زیاد است')
        self.assertEqual(self.checkout(saved_address=self.home.pk).status_code, 302)


class CheckoutLocationRequiredTests(CheckoutDeliveryBase):
    MANUAL = {'saved_address': '', 'first_name': 'علی', 'last_name': 'رضایی',
              'phone_number': '09121234567', 'address': 'تهران، خیابان ولیعصر، پلاک ۱۲'}

    def test_manual_address_without_point_is_blocked(self):
        resp = self.checkout(**self.MANUAL)
        self.assertEqual(Order.objects.count(), 0)
        self.assertContains(resp, 'موقعیت تحویل را روی نقشه مشخص کنید')

    def test_manual_address_with_point_works(self):
        resp = self.checkout(**self.MANUAL, latitude='35.728800', longitude='51.340000')
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Order.objects.get().vendor_orders.get().delivery_fee, self.expected_fee)

    def test_saved_address_without_coordinates_is_blocked(self):
        from accounts.models import UserAddress
        bare = UserAddress.objects.create(
            user=self.buyer, title='کار', full_name='سارا احمدی', phone_number='09120001111',
            province='تهران', city='تهران', address='خیابان آزادی پلاک ۵',
        )
        resp = self.checkout(saved_address=bare.pk)
        self.assertEqual(Order.objects.count(), 0)
        self.assertContains(resp, 'موقعیت تحویل را روی نقشه مشخص کنید')

    def test_store_without_distance_rules_needs_no_location(self):
        Store.objects.filter(pk=self.store.pk).update(delivery_fee_per_km=Decimal(0), delivery_radius_km=None)
        resp = self.checkout(**self.MANUAL)
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Order.objects.get().vendor_orders.get().delivery_fee, 10000)

    def test_point_outside_iran_rejected(self):
        resp = self.checkout(**self.MANUAL, latitude='48.85', longitude='2.35')
        self.assertEqual(Order.objects.count(), 0)
        self.assertContains(resp, 'خارج از محدوده‌ی ایران')

    def test_half_point_rejected(self):
        resp = self.checkout(**self.MANUAL, latitude='35.7', longitude='')
        self.assertEqual(Order.objects.count(), 0)
        self.assertContains(resp, 'موقعیت ناقص است')


class CheckoutRecalcTests(CheckoutDeliveryBase):
    def test_recalc_creates_no_order_and_shows_no_errors(self):
        resp = self.checkout(recalc='1', saved_address=self.home.pk)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(resp.context['payable_total'], 1000 + self.expected_fee)
        self.assertFalse(resp.context['form'].errors)

    def test_recalc_keeps_typed_manual_values(self):
        resp = self.checkout(recalc='1', saved_address='', first_name='علی', address='تهران، ولیعصر',
                             latitude='35.728800', longitude='51.340000')
        self.assertContains(resp, 'value="علی"')
        self.assertEqual(resp.context['point_label'], 'نقطه‌ی انتخابی روی نقشه')
        self.assertEqual(resp.context['groups'][0]['calc']['fee'], self.expected_fee)

    def test_recalc_with_other_address_changes_fee(self):
        from accounts.models import UserAddress
        far = UserAddress.objects.create(
            user=self.buyer, title='دور', full_name='سارا احمدی', phone_number='09120001111',
            province='تهران', city='تهران', address='خیابان آزادی پلاک ۵',
            latitude='35.740000', longitude='51.340000',     # ≈ ۴٫۴ کیلومتر
        )
        near = self.checkout(recalc='1', saved_address=self.home.pk).context['groups'][0]['calc']['fee']
        farther = self.checkout(recalc='1', saved_address=far.pk).context['groups'][0]['calc']['fee']
        self.assertGreater(farther, near)

    def test_active_location_button_shown_for_map_choice(self):
        self.client.post(reverse('stores:set_location'), {'lat': '35.7288', 'lng': '51.34', 'source': 'map'})
        resp = self.client.get(reverse('orders:order_create'))
        self.assertContains(resp, 'id="use-active-location"')


class StoreDeliveryFormTests(BaseCase):
    BASE = {'name': 'بهار مارکت', 'slug': 'bahar-market', 'neighborhood': 'گلشهر',
            'address': 'تهران، گلشهر، خیابان اول، پلاک ۳', 'phone_number': '02112345678',
            'min_order_amount': '0'}
    LOC = dict(latitude='35.7', longitude='51.3')

    def setUp(self):
        super().setUp()
        self.category = StoreCategory.objects.create(
            name='صنف فرم ارسال',
            slug='delivery-form-category',
        )
        self.required_data = {
            'categories': [str(self.category.pk)],
            'primary_category': str(self.category.pk),
        }
        for day in range(7):
            self.required_data[f'weekly_{day}_status'] = 'CLOSED'

    def form(self, **extra):
        from stores.forms import StoreRegisterForm
        return StoreRegisterForm({
            **self.BASE,
            **self.LOC,
            **self.required_data,
            **extra,
        })

    def test_delivery_mode_is_required_and_defaults_to_paid_for_new_stores(self):
        f = self.form()
        self.assertFalse(f.is_valid())
        self.assertIn('delivery_mode', f.errors)
        from stores.forms import StoreRegisterForm
        self.assertEqual(StoreRegisterForm().fields['delivery_mode'].initial, 'paid')   # رایگان خودکار انتخاب نمی‌شود

    def test_registration_requires_a_category_and_primary_category(self):
        f = self.form(categories=[], primary_category='')
        self.assertFalse(f.is_valid())
        self.assertIn('categories', f.errors)

        f = self.form(primary_category='')
        self.assertFalse(f.is_valid())
        self.assertIn('primary_category', f.errors)

    def test_registration_requires_all_seven_day_statuses(self):
        data = {
            **self.BASE,
            **self.LOC,
            **self.required_data,
            'delivery_mode': 'free',
        }
        data.pop('weekly_6_status')
        from stores.forms import StoreRegisterForm
        f = StoreRegisterForm(data)
        self.assertFalse(f.is_valid())
        self.assertIn('weekly_6_status', f.errors)

    def test_free_mode_clears_fees(self):
        f = self.form(delivery_mode='free', delivery_base_fee='9000', delivery_fee_per_km='1000',
                      free_delivery_threshold='500000')
        self.assertTrue(f.is_valid(), f.errors)
        cd = f.cleaned_data
        self.assertEqual((cd['delivery_base_fee'], cd['delivery_fee_per_km'], cd['free_delivery_threshold']), (0, 0, None))

    def test_paid_mode_requires_a_fee(self):
        f = self.form(delivery_mode='paid')
        self.assertFalse(f.is_valid())
        self.assertIn('delivery_base_fee', f.errors)
        f = self.form(delivery_mode='paid', free_delivery_threshold='500000')       # فقط سقف رایگان کافی نیست
        self.assertIn('delivery_base_fee', f.errors)
        self.assertTrue(self.form(delivery_mode='paid', delivery_base_fee='8000').is_valid())
        self.assertTrue(self.form(delivery_mode='paid', delivery_fee_per_km='2000', **self.LOC).is_valid())

    def test_threshold_empty_means_no_free_delivery(self):
        f = self.form(delivery_mode='paid', delivery_base_fee='8000')
        self.assertTrue(f.is_valid(), f.errors)
        self.assertIsNone(f.cleaned_data['free_delivery_threshold'])

    def test_store_location_is_required_even_when_radius_is_set(self):
        f = self.form(delivery_mode='free', delivery_radius_km='3', latitude='', longitude='')
        self.assertFalse(f.is_valid())
        self.assertIn('latitude', f.errors)
        self.assertTrue(self.form(delivery_mode='free', delivery_radius_km='3').is_valid())

    def test_store_location_is_required_even_when_per_km_fee_is_set(self):
        f = self.form(delivery_mode='paid', delivery_fee_per_km='2000', latitude='', longitude='')
        self.assertFalse(f.is_valid())
        self.assertIn('latitude', f.errors)
        self.assertTrue(self.form(delivery_mode='paid', delivery_fee_per_km='2000').is_valid())

    def test_ranges(self):
        self.assertIn('delivery_radius_km', self.form(delivery_mode='free', delivery_radius_km='0.2', **self.LOC).errors)
        self.assertIn('delivery_radius_km', self.form(delivery_mode='free', delivery_radius_km='500', **self.LOC).errors)
        self.assertIn('delivery_base_fee', self.form(delivery_mode='paid', delivery_base_fee='-1').errors)
        self.assertIn('delivery_base_fee', self.form(delivery_mode='paid', delivery_base_fee='99999999').errors)

    def test_zero_threshold_means_none(self):
        f = self.form(delivery_mode='paid', delivery_base_fee='8000', free_delivery_threshold='0')
        self.assertTrue(f.is_valid(), f.errors)
        self.assertIsNone(f.cleaned_data['free_delivery_threshold'])

    def test_register_page_shows_radios_without_preselected_free(self):
        self.client.force_login(User.objects.create_user('09127770001', password='pass12345!'))
        html = self.client.get(reverse('stores:store_register')).content.decode()
        self.assertIn('ارسال رایگان برای همه‌ی سفارش‌ها', html)
        self.assertIn('ارسال با هزینه (پیک)', html)
        self.assertRegex(html, r'value="paid"[^>]*checked|checked[^>]*value="paid"')
        self.assertNotRegex(html, r'value="free"[^>]*checked|checked[^>]*value="free"')

    def test_edit_page_has_delivery_section_and_saves(self):
        self.client.force_login(self.owner)
        resp = self.client.get(reverse('stores:store_edit'))
        self.assertContains(resp, 'تنظیمات ارسال (پیک)')
        payload = {
            'name': 'تست', 'neighborhood': 'محله', 'address': 'تهران، خیابان اول، پلاک ۳',
            'phone_number': '02112345678', 'is_open': 'on',
            'min_order_amount': '0', 'latitude': '35.700000', 'longitude': '51.340000',
            'delivery_mode': 'paid', 'delivery_radius_km': '4', 'delivery_base_fee': '8000',
            'delivery_fee_per_km': '1500', 'free_delivery_threshold': '300000',
        }
        payload.update({
            f'weekly_{day}_status': 'CLOSED'
            for day in range(7)
        })
        resp = self.client.post(reverse('stores:store_edit'), payload)
        self.assertEqual(resp.status_code, 302, getattr(resp, 'context', None) and resp.context['form'].errors)

        from stores.models import StoreEditRequest
        edit_request = StoreEditRequest.objects.get(
            store=self.store,
            status=StoreEditRequest.Status.PENDING,
        )
        self.assertEqual(edit_request.changes['delivery_mode'], 'paid')
        self.assertEqual(Decimal(edit_request.changes['delivery_radius_km']), Decimal('4'))
        self.assertEqual(Decimal(edit_request.changes['delivery_base_fee']), Decimal('8000'))
        self.assertEqual(Decimal(edit_request.changes['delivery_fee_per_km']), Decimal('1500'))
        self.assertEqual(Decimal(edit_request.changes['free_delivery_threshold']), Decimal('300000'))

    def test_delivery_text(self):
        self.assertEqual(Store(delivery_mode='free').delivery_text, 'ارسال رایگان')
        self.assertEqual(Store(delivery_mode='free', delivery_base_fee=Decimal(9000)).delivery_text, 'ارسال رایگان')
        text = Store(delivery_mode='paid', delivery_base_fee=Decimal(8000), delivery_fee_per_km=Decimal(1500),
                     free_delivery_threshold=Decimal(300000), delivery_radius_km=Decimal('3.5')).delivery_text
        for part in ('۸٬۰۰۰', '۱٬۵۰۰', '۳۰۰٬۰۰۰', '۳٫۵'):
            self.assertIn(part, text, part)
        self.assertNotIn('ارسال رایگان', text.split('(')[0])           # با هزینه است، نه رایگان
        self.assertIn('رایگان برای خرید بالای', text)
        no_threshold = Store(delivery_mode='paid', delivery_base_fee=Decimal(8000)).delivery_text
        self.assertNotIn('رایگان', no_threshold)

    def test_paid_store_never_shows_free_on_store_pages(self):
        Store.objects.filter(pk=self.store.pk).update(delivery_mode='paid', delivery_base_fee=Decimal(8000))
        for url in (reverse('stores:store_detail', args=[self.store.slug]), reverse('stores:store_list')):
            html = self.client.get(url).content.decode()
            self.assertNotIn('ارسال رایگان', html, url)
            self.assertIn('ارسال ۸٬۰۰۰ تومان', html, url)             # نشان کوتاه به‌جای متن بلند


class BrowseRangeTests(LocationBase):
    def test_out_of_range_store_badged_and_ranked_after_deliverable(self):
        Store.objects.filter(pk=self.near.pk).update(delivery_radius_km=Decimal('0.1'))   # ۳۰۰ متر فاصله > ۱۰۰ متر شعاع
        self.choose_home()
        resp = self.client.get(reverse('stores:store_list'))
        names = self.names(resp)
        self.assertLess(names.index('دور'), names.index('نزدیک'))
        self.assertContains(resp, 'به موقعیت شما ارسال نمی‌کند')

    def test_api_exposes_range_and_delivery_text(self):
        Store.objects.filter(pk=self.near.pk).update(delivery_radius_km=Decimal('0.1'))
        self.choose_home()
        rows = {s['name']: s for s in self.client.get(reverse('stores:nearby_json')).json()['stores']}
        self.assertTrue(rows['نزدیک']['out_of_range'])
        self.assertFalse(rows['دور']['out_of_range'])
        self.assertIn('delivery_text', rows['نزدیک'])


class InvoiceDisplayTests(CheckoutDeliveryBase):
    def _paid_order(self):
        self.checkout(saved_address=self.home.pk)
        order = Order.objects.get()
        finalize_payment(order)
        return order

    def test_customer_detail_and_track_show_delivery(self):
        order = self._paid_order()
        html = self.client.get(reverse('orders:order_detail', args=[order.id])).content.decode()
        self.assertIn('هزینه‌ی ارسال', html)
        self.assertIn(fm(order.get_total_cost()), html)
        track = self.client.get(reverse('orders:order_track'), {'order_id': order.id}).content.decode()
        self.assertIn(self.product.name, track)          # ایراد قدیمی: اقلام در صفحه‌ی پیگیری نمایش داده نمی‌شدند
        self.assertIn('هزینه‌ی ارسال', track)

    def test_vendor_sees_fee_distance_and_map_link(self):
        order = self._paid_order()
        vo = order.vendor_orders.get()
        self.client.force_login(self.owner)
        html = self.client.get(reverse('orders:vendor_order_detail', args=[vo.id])).content.decode()
        self.assertIn('openstreetmap.org', html)
        self.assertIn('فاصله‌ی تا مقصد', html)
        self.assertIn(fm(vo.get_total_cost()), html)


# ======================= مدیریت سفارش‌ها، تغییر وضعیت، آدرس دستی =======================
class VendorOrderTablesTests(BaseCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.owner)

    def _paid(self, user=None):
        order, vo = self.make_order(user=user)
        finalize_payment(order)
        vo.refresh_from_db()
        return order, vo

    def sections(self, **params):
        resp = self.client.get(reverse('orders:vendor_order_list', args=[self.store.slug]), params)
        return {sec['key']: sec['orders'] for sec in resp.context['sections']}, resp

    def test_orders_are_grouped_by_status_and_move_between_tables(self):
        _, vo = self._paid()
        sec, _ = self.sections()
        self.assertEqual(sec['pending'], [vo])                      # بعد از پرداخت: در حال بررسی
        vo.change_status('processing')
        sec, _ = self.sections()
        self.assertEqual((sec['pending'], sec['processing']), ([], [vo]))
        vo.refresh_from_db(); vo.change_status('shipped')
        sec, _ = self.sections()
        self.assertEqual((sec['processing'], sec['shipped']), ([], [vo]))
        vo.refresh_from_db(); vo.change_status('completed')
        sec, _ = self.sections()
        self.assertEqual(sec['completed'], [vo])
        self.assertEqual(sec['shipped'], [])

    def test_four_tables_rendered(self):
        _, resp = self.sections()
        html = resp.content.decode()
        for title in ('در حال بررسی', 'در حال آماده‌سازی', 'ارسال شده', 'تحویل داده شده', 'لغو شده'):
            self.assertIn(title, html)
        self.assertIn('name="q"', html)

    def test_search_by_order_number_and_tracking_code(self):
        o1, v1 = self._paid()
        o2, v2 = self._paid(user=self.other)
        sec, _ = self.sections(q=str(o2.id))
        self.assertEqual(sec['pending'], [v2])
        sec, _ = self.sections(q=v1.tracking_code)             # مثل «5/001»
        self.assertEqual(sec['pending'], [v1])
        sec, _ = self.sections(q='۱۲۳۴۵')                       # ارقام فارسی، سفارشی نیست
        self.assertEqual(sec['pending'], [])

    def test_search_rejects_non_numeric(self):
        self._paid()
        sec, resp = self.sections(q='abc')
        self.assertTrue(resp.context['invalid_query'])
        self.assertEqual(sec['pending'], [])

    def test_staff_can_view_vendor_order_list(self):
        staff = User.objects.create_user('09120000991', password='pass12345!')
        StoreMembership.objects.create(
            store=self.store, user=staff, role=StoreMembership.Role.STAFF,
        )
        self.client.force_login(staff)
        response = self.client.get(reverse('orders:vendor_order_list', args=[self.store.slug]))
        self.assertEqual(response.status_code, 200)

    def test_list_no_longer_changes_status(self):
        _, vo = self._paid()
        self.client.post(reverse('orders:vendor_order_list', args=[self.store.slug]),
                         {'order_id': vo.id, 'status': 'shipped'})
        vo.refresh_from_db()
        self.assertEqual(vo.status, 'pending')


class StatusActionTests(BaseCase):
    def setUp(self):
        super().setUp()
        order, self.vo = self.make_order(qty=2)
        finalize_payment(order)
        self.vo.refresh_from_db()
        self.client.force_login(self.owner)

    def act(self, status, **extra):
        return self.client.post(reverse('orders:vendor_order_status', args=[self.vo.id]), {'status': status, **extra})

    def cancel(self, **extra):
        return self.act('cancelled', **extra)

    def test_status_right_after_payment_is_pending(self):
        self.assertEqual(self.vo.status, 'pending')
        self.assertEqual(self.vo.get_status_display(), 'در حال بررسی')

    def test_staff_can_view_and_advance_but_cannot_cancel(self):
        staff = User.objects.create_user('09120000992', password='pass12345!')
        StoreMembership.objects.create(
            store=self.store, user=staff, role=StoreMembership.Role.STAFF,
        )
        self.client.force_login(staff)

        detail_url = reverse('orders:vendor_order_detail', args=[self.vo.id])
        response = self.client.get(detail_url)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'لغو مرسوله')

        response = self.act('processing')
        self.assertEqual(response.status_code, 302)
        self.vo.refresh_from_db()
        self.assertEqual(self.vo.status, 'processing')

        response = self.cancel(reason_choice='out_of_stock')
        self.assertEqual(response.status_code, 403)
        self.vo.refresh_from_db()
        self.assertEqual(self.vo.status, 'processing')

    def test_manager_can_cancel_order(self):
        manager = User.objects.create_user('09120000993', password='pass12345!')
        StoreMembership.objects.create(
            store=self.store, user=manager, role=StoreMembership.Role.MANAGER,
        )
        self.client.force_login(manager)

        list_response = self.client.get(
            reverse('orders:vendor_order_list', args=[self.store.slug])
        )
        detail_response = self.client.get(
            reverse('orders:vendor_order_detail', args=[self.vo.id])
        )
        self.assertEqual(list_response.status_code, 200)
        self.assertEqual(detail_response.status_code, 200)

        response = self.cancel(reason_choice='out_of_stock')
        self.assertEqual(response.status_code, 302)
        self.vo.refresh_from_db()
        self.assertEqual(self.vo.status, 'cancelled')

    def test_full_forward_flow(self):
        for expected in ('processing', 'shipped', 'completed'):
            self.act(expected); self.vo.refresh_from_db()
            self.assertEqual(self.vo.status, expected)
        self.assertEqual([(l.from_status, l.to_status) for l in self.vo.status_logs.all()],
                         [('pending', 'processing'), ('processing', 'shipped'), ('shipped', 'completed')])

    def test_no_going_back_anywhere(self):
        from itertools import product as cross
        order = ['pending', 'processing', 'shipped', 'completed']
        for i, current in enumerate(order):
            for target in order[:i]:
                self.assertNotIn(target, VendorOrder.ALLOWED_TRANSITIONS[current], (current, target))
        for target in order + ['cancelled']:
            self.assertNotIn(target, VendorOrder.ALLOWED_TRANSITIONS['cancelled'])
            self.assertNotIn(target, VendorOrder.ALLOWED_TRANSITIONS['completed'])
        # عملاً هم: بعد از ارسال، برگشت به آماده‌سازی ممکن نیست
        self.act('processing'); self.act('shipped'); self.act('processing'); self.vo.refresh_from_db()
        self.assertEqual(self.vo.status, 'shipped')
        self.act('completed'); self.act('shipped'); self.vo.refresh_from_db()
        self.assertEqual(self.vo.status, 'completed')

    def test_cannot_skip_steps(self):
        self.act('shipped'); self.act('completed'); self.vo.refresh_from_db()
        self.assertEqual(self.vo.status, 'pending')

    def test_detail_page_offers_only_forward_and_cancel(self):
        url = reverse('orders:vendor_order_detail', args=[self.vo.id])
        html = self.client.get(url).content.decode()
        self.assertIn('شروع آماده‌سازی', html)
        self.assertIn('لغو مرسوله', html)
        self.assertNotIn('بازگشت به «', html)
        self.act('processing'); self.act('shipped')
        html = self.client.get(url).content.decode()
        self.assertIn('تحویل داده شد', html)
        self.assertNotIn('بازگشت به «', html)
        self.assertNotIn('↩', html)

    def test_cancel_requires_reason_and_restores_stock_once(self):
        resp = self.cancel(); self.vo.refresh_from_db()
        self.assertEqual(self.vo.status, 'pending')                       # بدون علت لغو نمی‌شود
        self.cancel(reason_choice='other'); self.vo.refresh_from_db()
        self.assertEqual(self.vo.status, 'pending')                       # «سایر» توضیح می‌خواهد
        self.cancel(reason_choice='bogus'); self.vo.refresh_from_db()
        self.assertEqual(self.vo.status, 'pending')
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 3)
        self.cancel(reason_choice='out_of_stock'); self.vo.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual((self.vo.status, self.product.stock), ('cancelled', 5))
        self.assertEqual(self.vo.cancel_reason, 'اتمام موجودی کالا')
        self.cancel(reason_choice='out_of_stock'); self.act('processing'); self.vo.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual((self.vo.status, self.product.stock), ('cancelled', 5))   # دوباره کم/زیاد نشد

    def test_cancel_reason_with_extra_text_and_other(self):
        self.cancel(reason_choice='customer_request', reason_text='مشتری تماس گرفت')
        self.vo.refresh_from_db()
        self.assertEqual(self.vo.cancel_reason, 'درخواست مشتری — مشتری تماس گرفت')
        order, vo2 = self.make_order(user=self.other)
        finalize_payment(order)
        self.client.post(reverse('orders:vendor_order_status', args=[vo2.id]),
                         {'status': 'cancelled', 'reason_choice': 'other', 'reason_text': 'کالا آسیب دیده'})
        vo2.refresh_from_db()
        self.assertEqual(vo2.cancel_reason, 'کالا آسیب دیده')

    def test_cancel_reason_is_validated(self):
        self.cancel(reason_choice='other', reason_text='<script>alert(1)</script>'); self.vo.refresh_from_db()
        self.assertEqual(self.vo.status, 'pending')
        self.cancel(reason_choice='other', reason_text='خ' * 500); self.vo.refresh_from_db()
        self.assertEqual(self.vo.status, 'pending')

    def test_customer_sees_cancellation_and_reason(self):
        self.cancel(reason_choice='store_closed', reason_text='تعطیلی ناگهانی')
        order = self.vo.order
        self.client.force_login(order.user)
        for url in (reverse('orders:my_orders'), reverse('orders:order_detail', args=[order.id])):
            html = self.client.get(url).content.decode()
            self.assertIn('این مرسوله توسط فروشگاه لغو شد', html, url)
            self.assertIn('عدم امکان ارسال در این زمان', html, url)
            self.assertIn('تعطیلی ناگهانی', html, url)

    def test_other_orders_do_not_show_cancellation_message(self):
        order = self.vo.order
        self.client.force_login(order.user)
        self.assertNotIn('لغو شد', self.client.get(reverse('orders:my_orders')).content.decode())

    def test_status_history_is_recorded(self):
        self.act('processing'); self.act('shipped')
        logs = list(self.vo.status_logs.all())
        self.assertEqual([(l.from_status, l.to_status) for l in logs],
                         [('pending', 'processing'), ('processing', 'shipped')])
        self.assertEqual(logs[0].changed_by, self.owner)

    def test_only_owner_can_change_status(self):
        self.client.force_login(self.other)
        resp = self.act('processing'); self.vo.refresh_from_db()
        self.assertEqual((resp.status_code, self.vo.status), (404, 'pending'))

    def test_invalid_owner_membership_cannot_access_vendor_orders(self):
        # عضویت OWNER باقی می‌ماند، اما فروشگاه به Vendor کاربر دیگری منتقل می‌شود.
        new_vendor = Vendor.objects.create(user=self.other, name='فروشنده دیگر')
        self.store.vendor = new_vendor
        self.store.save(update_fields=['vendor'])
        self.client.force_login(self.owner)

        urls = (
            reverse('orders:vendor_order_list', args=[self.store.slug]),
            reverse('orders:vendor_order_detail', args=[self.vo.id]),
            reverse('orders:order_detail', args=[self.vo.order_id]),
        )
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)

        response = self.client.post(
            reverse('orders:vendor_order_status', args=[self.vo.id]),
            {'status': 'processing'},
        )
        self.vo.refresh_from_db()
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.vo.status, 'pending')

    def test_inactive_membership_cannot_access_vendor_orders(self):
        StoreMembership.objects.filter(
            store=self.store,
            user=self.owner,
        ).update(is_active=False)

        urls = (
            reverse('orders:vendor_order_list', args=[self.store.slug]),
            reverse('orders:vendor_order_detail', args=[self.vo.id]),
            reverse('orders:order_detail', args=[self.vo.order_id]),
        )

        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)

        response = self.cancel(reason_choice='out_of_stock')
        self.vo.refresh_from_db()
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.vo.status, 'pending')

    def test_member_of_one_store_cannot_access_another_stores_orders(self):
        other_vendor = Vendor.objects.create(
            user=self.other,
            name='فروشنده فروشگاه دوم',
        )
        other_store = Store.objects.create(
            vendor=other_vendor,
            name='فروشگاه دوم',
            slug='second-test-store',
            neighborhood='م',
            address='آدرس دوم',
            phone_number='021',
            is_active=True,
        )
        StoreMembership.objects.create(
            store=other_store,
            user=self.other,
            role=StoreMembership.Role.OWNER,
        )
        other_product = Product.objects.create(
            store=other_store,
            name='محصول فروشگاه دوم',
            price=2000,
            stock=5,
            is_active=True,
        )
        other_order = Order.objects.create(
            user=self.buyer,
            first_name='a',
            last_name='b',
            phone_number='09121234567',
            address='x',
        )
        other_vo = VendorOrder.objects.create(
            order=other_order,
            store=other_store,
            status='pending',
        )
        OrderItem.objects.create(
            vendor_order=other_vo,
            product=other_product,
            price=2000,
            quantity=1,
        )
        finalize_payment(other_order)

        urls = (
            reverse('orders:vendor_order_list', args=[other_store.slug]),
            reverse('orders:vendor_order_detail', args=[other_vo.id]),
            reverse('orders:order_detail', args=[other_order.id]),
        )

        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)

        response = self.client.post(
            reverse('orders:vendor_order_status', args=[other_vo.id]),
            {'status': 'processing'},
        )
        other_vo.refresh_from_db()
        self.assertEqual(response.status_code, 404)
        self.assertEqual(other_vo.status, 'pending')

    def test_get_not_allowed_and_bad_status(self):
        self.assertEqual(self.client.get(reverse('orders:vendor_order_status', args=[self.vo.id])).status_code, 405)
        self.act('hacked'); self.vo.refresh_from_db()
        self.assertEqual(self.vo.status, 'pending')

    def test_unpaid_order_shows_awaiting_payment_not_review(self):
        order, vo = self.make_order(user=self.other)            # پرداخت‌نشده
        self.client.force_login(self.other)
        html = self.client.get(reverse('orders:my_orders')).content.decode()
        self.assertIn('در انتظار پرداخت', html)
        self.assertNotIn('در حال بررسی', html)


class MyOrdersDisplayTests(CheckoutDeliveryBase):
    def test_total_and_saved_address_title_shown(self):
        self.checkout(saved_address=self.home.pk)
        order = Order.objects.get()
        self.assertEqual(order.address_title, 'منزل')
        html = self.client.get(reverse('orders:my_orders')).content.decode()
        self.assertIn(f'مبلغ کل: {fm(order.get_total_cost())} تومان', html)
        self.assertIn('تحویل به: <strong>منزل</strong>', html)

    def test_manual_address_text_shown_when_not_saved(self):
        self.checkout(saved_address='', first_name='علی', last_name='رضایی', phone_number='09121234567',
                      address='تهران، خیابان ولیعصر، پلاک ۱۲', latitude='35.728800', longitude='51.340000')
        self.assertEqual(Order.objects.get().address_title, '')
        html = self.client.get(reverse('orders:my_orders')).content.decode()
        self.assertIn('خیابان ولیعصر', html)


class SaveManualAddressTests(CheckoutDeliveryBase):
    MANUAL = {'saved_address': '', 'first_name': 'علی', 'last_name': 'رضایی', 'phone_number': '09121234567',
              'address': 'تهران، خیابان ولیعصر، پلاک ۱۲', 'latitude': '35.728800', 'longitude': '51.340000'}

    def test_checkbox_saves_address_and_titles_order(self):
        from accounts.models import UserAddress
        resp = self.checkout(**self.MANUAL, save_address='on', address_title='محل کار',
                             address_province='تهران', address_city='تهران')
        self.assertEqual(resp.status_code, 302)
        saved = UserAddress.objects.get(title='محل کار')
        self.assertEqual((saved.full_name, saved.province, float(saved.latitude)), ('علی رضایی', 'تهران', 35.7288))
        self.assertEqual(Order.objects.get().address_title, 'محل کار')
        self.assertFalse(saved.is_default)       # خانه از قبل پیش‌فرض بود

    def test_first_saved_address_becomes_default(self):
        from accounts.models import UserAddress
        UserAddress.objects.all().delete()
        self.checkout(**self.MANUAL, save_address='on', address_title='منزل',
                      address_province='تهران', address_city='تهران')
        self.assertTrue(UserAddress.objects.get().is_default)

    def test_without_checkbox_nothing_saved(self):
        from accounts.models import UserAddress
        before = UserAddress.objects.count()
        self.checkout(**self.MANUAL)
        self.assertEqual(UserAddress.objects.count(), before)

    def test_save_requires_title_province_city(self):
        from accounts.models import UserAddress
        before = UserAddress.objects.count()
        resp = self.checkout(**self.MANUAL, save_address='on')
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(UserAddress.objects.count(), before)
        self.assertContains(resp, 'برای ذخیره‌ی آدرس')

    def test_save_fields_follow_persian_rules(self):
        resp = self.checkout(**self.MANUAL, save_address='on', address_title='Home',
                             address_province='Tehran', address_city='تهران')
        self.assertEqual(Order.objects.count(), 0)
        self.assertContains(resp, 'فقط حروف فارسی')

    def test_checkout_page_has_save_checkbox(self):
        html = self.client.get(reverse('orders:order_create')).content.decode()
        self.assertIn('افزودن این آدرس به آدرس‌های من', html)
        self.assertIn('save-address-fields', html)


# ======================= ادمین، شیفت دوم، دسته‌بندی/واحد، پنل =======================
import datetime as _dt

from stores.models import Category


class AdminOrdersTests(CheckoutDeliveryBase):
    def setUp(self):
        super().setUp()
        self.checkout(saved_address=self.home.pk)
        self.order = Order.objects.get()
        finalize_payment(self.order)
        self.vo = self.order.vendor_orders.get()
        self.admin_user = User.objects.create_superuser('09120000006', password='pass12345!')
        self.client.force_login(self.admin_user)

    def changelist(self, **params):
        return self.client.get(reverse('admin:orders_order_changelist'), params)

    def test_changelist_shows_core_columns(self):
        resp = self.changelist()
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode()
        for expected in (self.store.name, 'منزل', self.vo.get_status_display(), '09120000001', 'سارا'):
            self.assertIn(expected, html)
        self.assertIn(str(self.order.get_total_cost()), html)

    def test_search_variants(self):
        for term, expected in (
            (str(self.order.id), 1), (self.vo.tracking_code, 1), ('09120000001', 1), ('سارا', 1),
            (self.store.name, 1), (self.product.name, 1), ('xyz-no-match', 0), ('99999', 0),
        ):
            resp = self.changelist(q=term)
            self.assertEqual(resp.status_code, 200, term)
            self.assertEqual(resp.context['cl'].result_count, expected, term)

    def test_filters(self):
        self.assertEqual(self.changelist(paid__exact='1').context['cl'].result_count, 1)
        self.assertEqual(self.changelist(paid__exact='0').context['cl'].result_count, 0)
        self.assertEqual(self.changelist(vendor_orders__status__exact='pending').context['cl'].result_count, 1)
        self.assertEqual(self.changelist(vendor_orders__status__exact='cancelled').context['cl'].result_count, 0)

    def test_detail_has_everything(self):
        resp = self.client.get(reverse('admin:orders_order_change', args=[self.order.id]))
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode()
        for expected in (
            self.vo.tracking_code, self.product.name, self.store.name, '09120000001',   # سفارش‌دهنده
            'سارا', 'احمدی', '09120001111',                                             # گیرنده (نام و نام خانوادگی جدا)
            'خیابان آزادی', 'منزل', 'هزینه‌ی ارسال', str(self.order.get_total_cost()),
            self.vo.get_status_display(), 'openstreetmap.org',
        ):
            self.assertIn(expected, html, expected)

    def test_orders_are_read_only(self):
        url = reverse('admin:orders_order_change', args=[self.order.id])
        resp = self.client.post(url, {'first_name': 'هکر'})
        self.assertEqual(resp.status_code, 403)
        self.order.refresh_from_db()
        self.assertNotEqual(self.order.first_name, 'هکر')
        self.assertEqual(self.client.get(reverse('admin:orders_order_add')).status_code, 403)

    def test_only_superuser_can_delete(self):
        staff = User.objects.create_user('09120000008', password='pass12345!', is_staff=True)
        from django.contrib.auth.models import Permission
        staff.user_permissions.add(*Permission.objects.filter(codename__in=['view_order', 'delete_order']))
        self.client.force_login(staff)
        resp = self.client.post(reverse('admin:orders_order_delete', args=[self.order.id]), {'post': 'yes'})
        self.assertEqual(resp.status_code, 403)
        self.assertTrue(Order.objects.filter(pk=self.order.pk).exists())

    def test_vendor_order_admin_pages(self):
        self.assertEqual(self.client.get(reverse('admin:orders_vendororder_changelist'), {'q': '1'}).status_code, 200)
        self.assertEqual(self.client.get(reverse('admin:orders_vendororder_changelist'), {'status__exact': 'processing'}).status_code, 200)
        self.assertEqual(self.client.get(reverse('admin:orders_vendororder_change', args=[self.vo.id])).status_code, 200)

    def test_staff_without_name_and_manual_address(self):
        self.order.address_title = ''
        self.order.save()
        resp = self.changelist()
        self.assertContains(resp, 'خیابان')                 # آدرس دستی/متن آدرس جای عنوان نمایش داده می‌شود


class CategoryUnitTests(BaseCase):
    def test_default_and_choices(self):
        cat = Category.objects.create(name='میوه', slug='fruit')
        self.assertEqual(cat.unit, 'عدد')
        cat.unit = 'کیلوگرم'; cat.save()
        p = Product.objects.create(store=self.store, name='سیب', price=5000, stock=3, category=cat)
        self.assertEqual(p.unit, 'کیلوگرم')
        self.assertEqual(Product.objects.create(store=self.store, name='بدون', price=1, stock=1).unit, 'عدد')

    def test_admin_add_category_with_unit(self):
        su = User.objects.create_superuser('09120000007', password='pass12345!')
        self.client.force_login(su)
        resp = self.client.get(reverse('admin:stores_category_add'))
        self.assertContains(resp, 'name="unit"')
        self.assertContains(resp, 'کیلوگرم')
        resp = self.client.post(reverse('admin:stores_category_add'), {'name': 'نوشیدنی', 'slug': 'drinks', 'unit': 'لیتر'})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Category.objects.get(slug='drinks').unit, 'لیتر')

    def test_unit_shown_on_product_and_store_pages(self):
        cat = Category.objects.create(name='میوه', slug='fruit', unit='کیلوگرم')
        p = Product.objects.create(store=self.store, name='سیب', price=5000, stock=3, category=cat, is_active=True)
        self.assertContains(self.client.get(reverse('stores:product_detail', args=[p.id])), '/ کیلوگرم')
        self.assertContains(self.client.get(reverse('stores:store_detail', args=[self.store.slug])), '/ کیلوگرم')


class TwoShiftTests(BaseCase):
    def at(self, h, m=0):
        from django.utils import timezone
        return _dt.datetime(2026, 10, 31, h, m, tzinfo=timezone.get_current_timezone())

    def two_shift_store(self):
        Store.objects.filter(pk=self.store.pk).update(
            opening_time=_dt.time(8), closing_time=_dt.time(13),
            opening_time2=_dt.time(16), closing_time2=_dt.time(22),
        )
        self.store.refresh_from_db()
        return self.store

    def test_open_in_both_shifts_closed_in_gap(self):
        s = self.two_shift_store()
        for hour, expected in ((7, False), (9, True), (12, True), (13, False), (14, False), (15, False),
                               (16, True), (21, True), (22, False), (23, False)):
            self.assertEqual(s.is_within_hours(self.at(hour)), expected, hour)

    def test_hours_text_and_next_opening(self):
        s = self.two_shift_store()
        self.assertEqual(s.hours_text, '۰۸:۰۰ تا ۱۳:۰۰ و ۱۶:۰۰ تا ۲۲:۰۰')
        self.assertEqual(s.next_opening_time(self.at(14)), _dt.time(16))     # وسط وقفه ← شیفت دوم
        self.assertEqual(s.next_opening_time(self.at(6)), _dt.time(8))
        self.assertEqual(s.next_opening_time(self.at(23)), _dt.time(8))      # فردا صبح

    def test_overnight_second_shift(self):
        Store.objects.filter(pk=self.store.pk).update(
            opening_time=_dt.time(8), closing_time=_dt.time(12),
            opening_time2=_dt.time(20), closing_time2=_dt.time(2),
        )
        self.store.refresh_from_db()
        self.assertTrue(self.store.is_within_hours(self.at(23)))
        self.assertTrue(self.store.is_within_hours(self.at(1)))
        self.assertFalse(self.store.is_within_hours(self.at(15)))

    def test_single_shift_still_works(self):
        Store.objects.filter(pk=self.store.pk).update(opening_time=_dt.time(8), closing_time=_dt.time(22))
        self.store.refresh_from_db()
        self.assertTrue(self.store.is_within_hours(self.at(12)))
        self.assertEqual(self.store.hours_text, '۰۸:۰۰ تا ۲۲:۰۰')

    def weekly_form(self, overrides=None):
        from stores.forms import StoreRegisterForm
        from stores.models import StoreWeeklyHours

        category = StoreCategory.objects.create(
            name='صنف آزمایشی',
            slug=f'test-weekly-category-{StoreCategory.objects.count()}',
        )

        data = {
            'name': 'بهار مارکت',
            'slug': 'bahar-market',
            'neighborhood': 'گلشهر',
            'address': 'تهران، گلشهر، خیابان اول، پلاک ۳',
            'phone_number': '02112345678',
            'min_order_amount': '0',
            'latitude': '35.700000',
            'longitude': '51.340000',
            'delivery_mode': Store.DELIVERY_FREE,
            'categories': [str(category.pk)],
            'primary_category': str(category.pk),
        }

        for day in range(7):
            prefix = f'weekly_{day}_'
            data.update({
                prefix + 'status': StoreWeeklyHours.Status.REGULAR,
                prefix + 'shift_count': '1',
                prefix + 'opening_time': '08:00',
                prefix + 'closing_time': '22:00',
                prefix + 'opening_time2': '',
                prefix + 'closing_time2': '',
            })

        if overrides:
            data.update(overrides)

        return StoreRegisterForm(data)

    def test_form_accepts_two_shifts(self):
        f = self.weekly_form({
            'weekly_0_shift_count': '2',
            'weekly_0_opening_time': '08:00',
            'weekly_0_closing_time': '13:00',
            'weekly_0_opening_time2': '16:00',
            'weekly_0_closing_time2': '22:00',
        })
        self.assertTrue(f.is_valid(), f.errors)

        monday = f.cleaned_data['weekly_hours_data'][0]
        self.assertEqual(monday['opening_time'], _dt.time(8))
        self.assertEqual(monday['closing_time'], _dt.time(13))
        self.assertEqual(monday['opening_time2'], _dt.time(16))
        self.assertEqual(monday['closing_time2'], _dt.time(22))

    def test_form_second_shift_requires_times(self):
        f = self.weekly_form({
            'weekly_0_shift_count': '2',
            'weekly_0_opening_time2': '16:00',
            'weekly_0_closing_time2': '',
        })
        self.assertFalse(f.is_valid())
        self.assertTrue(
            'weekly_0_opening_time2' in f.errors
            or 'weekly_0_closing_time2' in f.errors
            or '__all__' in f.errors,
            f.errors,
        )

    def test_form_rejects_overlap_touching_and_equal(self):
        cases = (
            ('12:00', '18:00'),  # هم‌پوشانی
            ('13:00', '18:00'),  # تماس دو شیفت
            ('07:00', '09:00'),  # هم‌پوشانی از ابتدای روز
            ('16:00', '16:00'),  # شروع و پایان یکسان
        )

        for opening, closing in cases:
            with self.subTest(opening=opening, closing=closing):
                f = self.weekly_form({
                    'weekly_0_shift_count': '2',
                    'weekly_0_opening_time': '08:00',
                    'weekly_0_closing_time': '13:00',
                    'weekly_0_opening_time2': opening,
                    'weekly_0_closing_time2': closing,
                })
                self.assertFalse(f.is_valid(), f.errors)

    def test_form_overnight_overlap_detected(self):
        f = self.weekly_form({
            'weekly_0_shift_count': '2',
            'weekly_0_opening_time': '18:00',
            'weekly_0_closing_time': '02:00',
            'weekly_0_opening_time2': '01:00',
            'weekly_0_closing_time2': '05:00',
        })
        self.assertFalse(f.is_valid(), f.errors)

    def test_closed_and_24_hour_days_need_no_hours(self):
        from stores.models import StoreWeeklyHours

        f = self.weekly_form({
            'weekly_0_status': StoreWeeklyHours.Status.CLOSED,
            'weekly_0_opening_time': '',
            'weekly_0_closing_time': '',
            'weekly_0_opening_time2': '',
            'weekly_0_closing_time2': '',
            'weekly_1_status': StoreWeeklyHours.Status.OPEN_24H,
            'weekly_1_opening_time': '',
            'weekly_1_closing_time': '',
            'weekly_1_opening_time2': '',
            'weekly_1_closing_time2': '',
        })
        self.assertTrue(f.is_valid(), f.errors)

        monday, tuesday = f.cleaned_data['weekly_hours_data'][:2]
        for row in (monday, tuesday):
            self.assertIsNone(row['opening_time'])
            self.assertIsNone(row['closing_time'])
            self.assertIsNone(row['opening_time2'])
            self.assertIsNone(row['closing_time2'])


    def test_closed_and_24_hour_days_ignore_submitted_time_values(self):
        from stores.models import StoreWeeklyHours

        f = self.weekly_form({
            'weekly_0_status': StoreWeeklyHours.Status.CLOSED,
            'weekly_0_opening_time': '08:00',
            'weekly_0_closing_time': '22:00',
            'weekly_1_status': StoreWeeklyHours.Status.OPEN_24H,
            'weekly_1_opening_time': '09:00',
            'weekly_1_closing_time': '17:00',
        })
        self.assertTrue(f.is_valid(), f.errors)
        monday, tuesday = f.cleaned_data['weekly_hours_data'][:2]
        for row in (monday, tuesday):
            self.assertIsNone(row['opening_time'])
            self.assertIsNone(row['closing_time'])
            self.assertIsNone(row['opening_time2'])
            self.assertIsNone(row['closing_time2'])

    def test_one_shift_discards_second_shift_values(self):
        f = self.weekly_form({
            'weekly_0_shift_count': '1',
            'weekly_0_opening_time2': '16:00',
            'weekly_0_closing_time2': '22:00',
        })
        self.assertTrue(f.is_valid(), f.errors)

        monday = f.cleaned_data['weekly_hours_data'][0]
        self.assertIsNone(monday['opening_time2'])
        self.assertIsNone(monday['closing_time2'])

    def test_register_page_renders_all_weekly_fields(self):
        self.client.force_login(self.owner)
        response = self.client.get(reverse('stores:store_register'))
        self.assertEqual(response.status_code, 200)

        html = response.content.decode()
        for day in range(7):
            self.assertIn(f'name="weekly_{day}_status"', html)
            self.assertIn(f'name="weekly_{day}_opening_time"', html)
            self.assertIn(f'name="weekly_{day}_closing_time"', html)

    def test_edit_page_prefills_weekly_hours(self):
        from stores.models import StoreWeeklyHours
        from stores.forms import StoreEditForm

        for day in range(7):
            if day == 0:
                StoreWeeklyHours.objects.create(
                    store=self.store,
                    day_of_week=day,
                    status=StoreWeeklyHours.Status.REGULAR,
                    opening_time=_dt.time(9),
                    closing_time=_dt.time(14),
                )
            elif day == 1:
                StoreWeeklyHours.objects.create(
                    store=self.store,
                    day_of_week=day,
                    status=StoreWeeklyHours.Status.OPEN_24H,
                )
            else:
                StoreWeeklyHours.objects.create(
                    store=self.store,
                    day_of_week=day,
                    status=StoreWeeklyHours.Status.CLOSED,
                )

        form = StoreEditForm(instance=self.store)

        self.assertEqual(
            form.initial['weekly_0_status'],
            StoreWeeklyHours.Status.REGULAR,
        )
        self.assertEqual(form.initial['weekly_0_opening_time'], _dt.time(9))
        self.assertEqual(form.initial['weekly_0_closing_time'], _dt.time(14))
        self.assertEqual(
            form.initial['weekly_1_status'],
            StoreWeeklyHours.Status.OPEN_24H,
        )
        for day in range(7):
            self.assertIn(f'weekly_{day}_status', form.fields)

    def test_closed_in_gap_offers_next_shift(self):
        s = self.two_shift_store()
        from unittest import mock
        with mock.patch('django.utils.timezone.localtime', return_value=self.at(14)):
            self.assertEqual(s.opening_text, '۱۶:۰۰')
            self.assertFalse(s.is_within_hours())


class DashboardProductsTests(BaseCase):
    def setUp(self):
        super().setUp()
        self.fruit = Category.objects.create(name='میوه', slug='fruit', unit='کیلوگرم')
        self.dairy = Category.objects.create(name='لبنیات', slug='dairy')
        Product.objects.create(store=self.store, name='سیب', price=5, stock=0, category=self.fruit)
        Product.objects.create(store=self.store, name='شیر کم‌چرب', price=5, stock=4, category=self.dairy)
        Product.objects.create(store=self.store, name='موز', price=5, stock=4, category=self.fruit)
        self.client.force_login(self.owner)

    def groups(self, **params):
        resp = self.client.get(reverse('stores:vendor_dashboard'), params)
        return [(g['category'].name if g['category'] else None, [p.name for p in g['products']])
                for g in resp.context['product_groups']], resp

    def test_grouped_by_category_with_uncategorized_last(self):
        groups, _ = self.groups()
        self.assertEqual([g[0] for g in groups], ['لبنیات', 'میوه', None])        # الفبایی؛ بدون‌دسته آخر
        self.assertEqual(dict(groups)['میوه'], ['سیب', 'موز'])
        self.assertEqual(dict(groups)[None], ['شیر'])

    def test_out_of_stock_badge_only_for_zero_stock(self):
        _, resp = self.groups()
        html = resp.content.decode()
        self.assertEqual(html.count('bi-exclamation-triangle-fill"></i> اتمام موجودی'), 1)
        self.assertIn('واحد: کیلوگرم', html)

    def test_search_filters_products(self):
        groups, resp = self.groups(pq='موز')
        self.assertEqual(groups, [('میوه', ['موز'])])
        self.assertContains(resp, 'name="pq"')
        groups, resp = self.groups(pq='ناموجود')
        self.assertEqual(groups, [])
        self.assertContains(resp, 'پیدا نشد')

    def test_search_does_not_leak_other_stores(self):
        other_vendor = Vendor.objects.create(user=self.other, name=self.other.mobile)
        other = Store.objects.create(
            vendor=other_vendor, name='دیگر', slug='other', neighborhood='م',
            address='آدرس', phone_number='021', is_active=True,
        )
        StoreMembership.objects.create(
            store=other, user=self.other, role=StoreMembership.Role.OWNER,
        )
        Product.objects.create(store=other, name='موز دیگران', price=5, stock=1)
        groups, _ = self.groups(pq='موز')
        self.assertEqual(groups, [('میوه', ['موز'])])

    def test_orders_counter_is_red_circle_outside_button(self):
        html = self.client.get(reverse('stores:vendor_dashboard')).content.decode()
        self.assertNotIn('rounded-circle bg-danger', html)                        # بدون سفارش: دایره نیست
        order, vo = self.make_order()
        finalize_payment(order)
        html = self.client.get(reverse('stores:vendor_dashboard')).content.decode()
        self.assertIn('rounded-circle bg-danger', html)
        button_end = html.index('مدیریت سفارش‌ها', html.index('btn-custom-purple')) 
        self.assertLess(button_end, html.index('rounded-circle bg-danger'))       # بعد از دکمه، نه داخل آن
        self.assertNotIn('badge bg-light text-dark ms-1 font-monospace', html)


class StorePagesTests(BaseCase):
    def test_empty_store_message(self):
        Product.objects.all().delete()
        resp = self.client.get(reverse('stores:store_detail', args=[self.store.slug]))
        self.assertContains(resp, 'هنوز محصولی ثبت نشده است.')

    def test_stock_number_hidden_from_customers(self):
        Product.objects.filter(pk=self.product.pk).update(stock=37)
        html = self.client.get(reverse('stores:product_detail', args=[self.product.id])).content.decode()
        self.assertNotIn('37', html)
        self.assertNotIn('موجود در انبار', html)
        self.assertIn('موجود', html)

    def test_cart_back_button_style_matches_store_page(self):
        cart = self.client.get(reverse('cart:cart_detail')).content.decode()
        store = self.client.get(reverse('stores:store_detail', args=[self.store.slug])).content.decode()
        self.assertIn('class="fm-back"', cart)
        self.assertIn('class="fm-back"', store)
        self.assertLess(cart.index('سبد خرید شما'), cart.index('بازگشت به لیست فروشگاه‌ها'))


# ======================= چیدمان نوار بالا و عرض صفحه =======================
from common.jalali import format_money as fm


def read_css():
    from pathlib import Path
    from django.conf import settings
    return (Path(settings.BASE_DIR) / 'static' / 'css' / 'freshmarket.css').read_text(encoding='utf-8')


class NavbarTests(BaseCase):
    def nav_html(self, url=None):
        html = self.client.get(url or reverse('stores:store_list')).content.decode()
        start = html.index('id="fm-navbar"')
        nav = html[start:html.index('</nav>', start)]
        return re.sub(r'<!--.*?-->', '', nav, flags=re.S)      # کامنت‌های HTML جزو متن دیده‌شده نیستند

    def test_guest_nav(self):
        nav = self.nav_html()
        self.assertIn('ورود / ثبت‌نام', nav)
        self.assertNotIn('حساب کاربری', nav)
        self.assertNotIn('سلام', nav)
        self.assertNotIn('ورود به پنل فروشگاه من', nav)
        self.assertNotIn('خروج', nav)
        self.assertNotIn('FreshMarket', nav)

    def test_logged_in_nav_replaces_login_with_account_and_hello(self):
        self.client.force_login(self.buyer)
        nav = self.nav_html()
        self.assertNotIn('ورود / ثبت‌نام', nav)
        self.assertIn('حساب کاربری', nav)
        self.assertNotIn('حساب کاربری من', nav)           # برچسب کوتاه شد
        self.assertIn('سلام 09120000001', nav)
        self.assertNotIn('خروج', nav)                 # خروج فقط از «حساب کاربری من»
        self.assertNotIn('ورود به پنل فروشگاه من', nav)   # فروشگاه ندارد

    def test_hello_uses_first_name(self):
        User.objects.filter(pk=self.buyer.pk).update(first_name='رضا')
        self.client.force_login(self.buyer)
        self.assertIn('سلام رضا', self.nav_html())

    def test_store_button_only_for_approved_store_owner(self):
        self.client.force_login(self.owner)                                  # فروشگاه تأییدشده
        self.assertIn('ورود به پنل فروشگاه من', self.nav_html())
        Store.objects.filter(pk=self.store.pk).update(is_active=False)       # هنوز تأیید نشده
        self.assertNotIn('ورود به پنل فروشگاه من', self.nav_html())
        self.client.force_login(self.other)                                  # صاحب فروشگاه نیست
        self.assertNotIn('ورود به پنل فروشگاه من', self.nav_html())

    def test_order_of_elements_in_dom(self):
        self.client.force_login(self.owner)
        nav = self.nav_html()
        order = [nav.index(x) for x in ('fm-logo', 'ورود به پنل فروشگاه من', 'name="q"', 'سلام', 'حساب کاربری', 'سبد خرید')]
        self.assertEqual(order, sorted(order))        # راست→چپ: لوگو، پنل، جستجو، سلام، حساب، سبد

    def test_logo_links_home_with_wink(self):
        nav = self.nav_html()
        self.assertIn(f'href="{reverse("stores:store_list")}"', nav)
        self.assertIn('😊', nav)
        self.assertIn('😉', nav)

    def test_search_box_in_nav_keeps_query_and_works(self):
        nav = self.nav_html(reverse('stores:store_list') + '?q=شیر')
        self.assertIn('value="شیر"', nav)
        resp = self.client.get(reverse('stores:store_list'), {'q': 'شیر'})
        self.assertContains(resp, 'نتایج جستجو برای')
        self.assertEqual([p.name for p in resp.context['products']], ['شیر'])

    def test_search_box_present_on_other_pages_and_escaped(self):
        resp = self.client.get(reverse('cart:cart_detail'), {'q': '"><script>alert(1)</script>'})
        self.assertContains(resp, 'name="q"')
        self.assertNotContains(resp, '<script>alert(1)</script>')

    def test_old_home_heading_and_inline_search_removed(self):
        html = self.client.get(reverse('stores:store_list')).content.decode()
        self.assertNotIn('خرید از فروشگاه‌های محلی FreshMarket', html)
        self.assertNotIn('محصول دلخواه خود را میان تمام فروشگاه‌ها جستجو و مقایسه کنید', html)
        self.assertEqual(html.count('name="q"'), 1)       # فقط کادر جستجوی نوار بالا

    def test_logout_still_available_from_profile(self):
        self.client.force_login(self.buyer)
        html = self.client.get(reverse('accounts:profile')).content.decode()
        self.assertIn('globalLogoutModal', html)
        self.assertIn('خروج از حساب', html)

    def test_cart_badge_element_kept_for_js(self):
        self.assertIn('id="cart-count"', self.nav_html())

    def test_layout_is_fluid(self):
        html = self.client.get(reverse('stores:store_list')).content.decode()
        self.assertNotIn('max-width: 1140px', html)
        self.assertIn('.container { max-width: 100% !important;', read_css())
        self.client.force_login(self.owner)
        for name in ('accounts:profile', 'stores:vendor_dashboard', 'stores:store_map'):
            self.assertNotIn('max-width: 1140px', self.client.get(reverse(name)).content.decode(), name)

    def test_search_page_has_back_button(self):
        resp = self.client.get(reverse('stores:store_list'), {'q': 'شیر'})
        self.assertContains(resp, 'بازگشت به لیست فروشگاه‌ها')


# ======================= دور سوم اصلاحات: نوار واکنش‌گرا، سبد، جدول مدیریت سفارش =======================
class ResponsiveNavbarTests(BaseCase):
    def html(self):
        return self.client.get(reverse('stores:store_list')).content.decode()

    def test_search_placeholder_centered_and_bolder(self):
        css = read_css()
        self.assertIn('.fm-search input:placeholder-shown { text-align: center; }', css)
        self.assertRegex(css, r'\.fm-search input::placeholder \{[^}]*font-weight: 600')
        self.assertIn('placeholder="جستجوی محصول در میان تمام فروشگاه‌ها..."', self.html())

    def test_navbar_has_responsive_rules_and_wraps(self):
        html, css = self.html(), read_css()
        self.assertIn('flex-wrap: wrap', css)
        self.assertIn('@media (max-width: 767.98px)', css)
        self.assertIn('.fm-search { order: 5; flex-basis: 100%; }', css)      # موبایل: جستجو ردیف دوم
        self.assertIn('fm-nav-group first', html)
        self.assertNotIn('style="max-width: 1140px', html)

    def test_buttons_have_text_hidden_on_small_screens_but_accessible(self):
        self.client.force_login(self.owner)
        html = self.html()
        nav = html[html.index('id="fm-navbar"'):html.index('</nav>')]
        for label in ('ورود به پنل فروشگاه من', 'حساب کاربری', 'سبد خرید'):
            self.assertIn(f'aria-label="{label}"', nav)          # در حالت فقط‌آیکون هم برای صفحه‌خوان‌ها خوانا
        self.assertGreaterEqual(nav.count('fm-nav-label'), 3)
        self.assertEqual(nav.count('icon-only-sm'), 3)

    def test_guest_login_button_short_label_on_mobile(self):
        nav = self.html()
        nav = nav[nav.index('id="fm-navbar"'):nav.index('</nav>')]
        self.assertIn('d-none d-md-inline">ورود / ثبت‌نام', nav)
        self.assertIn('d-md-none">ورود<', nav)


class CartPageTests(BaseCase):
    def test_only_one_arrow_back_link_remains(self):
        html = self.client.get(reverse('cart:cart_detail')).content.decode()
        self.assertEqual(html.count('بازگشت به لیست فروشگاه‌ها'), 1)
        self.assertNotIn('class="back-link"', html)
        self.assertIn('class="fm-back"', html)
        self.assertNotIn('btn-warning', html)               # دکمه‌ی زرد حذف شد
        # حالت سبد پر هم همین‌طور
        self.client.post(reverse('cart:cart_add', args=[self.product.id]), {'quantity': 1})
        html = self.client.get(reverse('cart:cart_detail')).content.decode()
        self.assertEqual(html.count('بازگشت به لیست فروشگاه‌ها'), 1)


class VendorOrdersPageUITests(BaseCase):
    def setUp(self):
        super().setUp()
        order, self.vo = self.make_order()
        finalize_payment(order)
        self.vo.refresh_from_db()
        self.client.force_login(self.owner)
        self.html = self.client.get(reverse('orders:vendor_order_list', args=[self.store.slug])).content.decode()

    def test_column_header_renamed(self):
        self.assertIn('>وضعیت مرسوله</th>', self.html)
        self.assertNotIn('جزئیات / تغییر وضعیت', self.html)
        self.assertNotIn('مشاهده و تغییر وضعیت', self.html)

    def test_status_is_plain_badge_not_a_link(self):
        row = self.html[self.html.index('<tbody>'):self.html.index('</tbody>')]
        self.assertIn('در حال بررسی', row)
        badge = row[row.index('<span class="badge px-3 py-2 fs-6'):]
        badge = badge[:badge.index('</span>')]
        self.assertNotIn('<a ', badge)
        self.assertNotIn('btn-primary', row)                       # کادر آبیِ قدیمی حذف شد

    def test_tracking_code_is_the_only_link_to_details(self):
        detail_url = reverse('orders:vendor_order_detail', args=[self.vo.id])
        row = self.html[self.html.index('<tbody>'):self.html.index('</tbody>')]
        self.assertEqual(row.count(f'href="{detail_url}"'), 1)
        self.assertIn(self.vo.tracking_code, row)
        link = row[row.index(f'href="{detail_url}"'):]
        self.assertIn(self.vo.tracking_code, link[:link.index('</a>')])

    def test_badge_shows_current_status_in_each_table(self):
        self.vo.change_status('processing'); self.vo.refresh_from_db(); self.vo.change_status('shipped')
        html = self.client.get(reverse('orders:vendor_order_list', args=[self.store.slug])).content.decode()
        shipped = html[html.index('id="section-shipped"'):html.index('id="section-completed"')]
        self.assertIn('>ارسال شده</span>', shipped)


# ======================= نقشه: Referer برای کاشی‌ها =======================
class MapTileTests(BaseCase):
    def test_referrer_policy_header_lets_origin_through(self):
        resp = self.client.get(reverse('stores:store_list'))
        self.assertEqual(resp['Referrer-Policy'], 'strict-origin-when-cross-origin')   # نه same-origin

    def test_every_tile_layer_sets_referrer_policy(self):
        self.client.force_login(self.owner)
        for name in ('stores:store_map', 'stores:store_list', 'accounts:profile', 'stores:store_edit'):
            html = self.client.get(reverse(name)).content.decode()
            self.assertIn("referrerPolicy: 'origin'", html, name)

    def test_tile_url_is_configurable_and_escaped(self):
        with self.settings(MAP_TILE_URL="https://tiles.example.ir/{z}/{x}/{y}.png?k='x'</script>",
                           MAP_TILE_ATTRIBUTION="© <b>نقشه</b>"):
            html = self.client.get(reverse('stores:store_list')).content.decode()
        self.assertIn('https://tiles.example.ir/{z}/{x}/{y}.png', html)
        self.assertNotIn("</script>'", html)               # تزریق به اسکریپت ممکن نیست
        self.assertNotIn('<b>نقشه</b>', html)

    def test_default_tile_server_unchanged(self):
        html = self.client.get(reverse('stores:store_list')).content.decode()
        self.assertIn('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', html)
        self.assertIn('OpenStreetMap', html)


# ======================= سیستم طراحی: فایل‌های محلی، رنگ، هدر، کارت محصول =======================
class DesignSystemTests(BaseCase):
    def test_local_assets_exist_and_licenses_kept(self):
        from pathlib import Path
        from django.conf import settings
        root = Path(settings.BASE_DIR) / 'static'
        for rel in ('css/freshmarket.css', 'vendor/bootstrap-icons/bootstrap-icons.min.css',
                    'vendor/bootstrap-icons/fonts/bootstrap-icons.woff2', 'vendor/bootstrap-icons/LICENSE.txt',
                    'vendor/vazirmatn/Vazirmatn-Variable.woff2', 'vendor/vazirmatn/OFL.txt',
                    *(f'vendor/vazirmatn/FD/Vazirmatn-FD-{w}.woff2' for w in ('Regular', 'Medium', 'SemiBold', 'Bold', 'ExtraBold'))):
            self.assertTrue((root / rel).is_file(), rel)

    def test_every_font_url_in_css_points_to_a_real_file(self):
        from pathlib import Path
        from django.conf import settings
        css_dir = Path(settings.BASE_DIR) / 'static' / 'css'
        urls = re.findall(r"url\('([^']+)'\)", read_css())
        self.assertGreaterEqual(len(urls), 6)
        for u in urls:
            self.assertTrue((css_dir / u).resolve().is_file(), u)
        icons_css = (Path(settings.BASE_DIR) / 'static' / 'vendor' / 'bootstrap-icons' / 'bootstrap-icons.min.css').read_text()
        for u in re.findall(r'url\("?\./(fonts/[^"?)]+)', icons_css):
            self.assertTrue((Path(settings.BASE_DIR) / 'static' / 'vendor' / 'bootstrap-icons' / u).is_file(), u)

    def test_base_links_local_css_and_no_cdn_for_icons_or_fonts(self):
        html = self.client.get(reverse('stores:store_list')).content.decode()
        self.assertIn('/static/css/freshmarket.css', html)
        self.assertIn('/static/vendor/bootstrap-icons/bootstrap-icons.min.css', html)
        self.assertLess(html.index('bootstrap.rtl.min.css'), html.index('freshmarket.css'))   # بعد از بوت‌استرپ (برای override)
        self.assertNotIn('<style>', html[:html.index('</head>')])                          # CSS داخل‌صفحه‌ای نیست

    def test_palette_tokens_and_bootstrap_remap(self):
        css = read_css()
        for token in ('--fm-primary: #15803D', '--fm-accent: #FFC83D', '--fm-text: #1F2937', '--fm-bg: #F6F7F8',
                      '--fm-border: #E5E7EB', '--fm-danger: #DC2626', '--bs-primary: #15803D', '--bs-success: #15803D'):
            self.assertIn(token, css, token)
        self.assertIn("'Vazirmatn FD'", css)
        for old_blue in ('#0d6efd', '#007bff'):
            self.assertNotIn(old_blue, css.lower())

    def test_nav_uses_bootstrap_icons_not_emoji_or_fontawesome(self):
        self.client.force_login(self.owner)
        html = self.client.get(reverse('stores:store_list')).content.decode()
        nav = re.sub(r'<!--.*?-->', '', html[html.index('id="fm-navbar"'):html.index('</nav>')], flags=re.S)
        for icon in ('bi-shop', 'bi-person-circle', 'bi-cart3', 'bi-search'):
            self.assertIn(icon, nav, icon)
        self.assertNotIn('fas fa-', nav)
        self.assertNotIn('🛒', nav)

    def test_money_filter(self):
        from django.template import Context, Template
        out = Template('{% load jalali %}{{ v|money }}').render(Context({'v': 1234567}))
        self.assertEqual(out, '۱٬۲۳۴٬۵۶۷')
        self.assertEqual(Template('{% load jalali %}{{ v|money }}').render(Context({'v': Decimal('25000')})), '۲۵٬۰۰۰')
        self.assertEqual(Template('{% load jalali %}{{ v|money }}').render(Context({'v': None})), 'None')


class ProductCardTests(BaseCase):
    def store_html(self):
        return self.client.get(reverse('stores:store_detail', args=[self.store.slug])).content.decode()

    def test_store_page_uses_new_card_and_grid(self):
        html = self.store_html()
        self.assertIn('class="fm-grid"', html)
        self.assertIn('fm-product', html)
        self.assertNotIn('<style>', html[html.index('{% block'):] if '{% block' in html else html)
        self.assertNotIn('class="product-grid"', html)

    def test_card_content(self):
        cat = Category.objects.create(name='میوه', slug='fruit', unit='کیلوگرم')
        Product.objects.filter(pk=self.product.pk).update(price=25000, category=cat)
        html = self.store_html()
        self.assertIn('۲۵٬۰۰۰', html)                      # قیمت با جداکننده و ارقام فارسی
        self.assertIn('/ کیلوگرم', html)
        self.assertIn('افزودن</button>', html)
        self.assertIn('bi-cart-plus', html)
        self.assertIn('class="qty-input"', html)
        self.assertIn('ajax-overlay-msg', html)           # پیام موفقیت روی کارت (برای هندلر سراسری)

    def test_card_has_placeholder_without_image(self):
        self.assertIn('fm-product__placeholder', self.store_html())

    def test_soldout_card(self):
        Product.objects.filter(pk=self.product.pk).update(stock=0)
        html = self.store_html()
        self.assertIn('fm-product--soldout', html)
        self.assertIn('اتمام موجودی', html)
        self.assertNotIn('class="add-to-cart-form', html)

    def test_closed_store_card_has_no_form(self):
        Store.objects.filter(pk=self.store.pk).update(is_open=False)
        html = self.store_html()
        self.assertIn('فروشگاه سفارش نمی‌پذیرد', html)
        self.assertNotIn('class="add-to-cart-form', html)

    def test_global_qty_functions_in_base_only_once(self):
        html = self.store_html()
        self.assertEqual(html.count('function incrementQty'), 1)
        self.assertEqual(html.count('function decrementQty'), 1)

    def test_search_results_use_same_card_with_store_and_cart(self):
        Store.objects.filter(pk=self.store.pk).update(delivery_mode='free')
        resp = self.client.get(reverse('stores:store_list'), {'q': 'شیر'})
        html = resp.content.decode()
        self.assertIn('fm-product', html)
        self.assertIn(self.store.name, html)                          # نام فروشگاه روی کارت
        self.assertIn('fm-chip--accent', html)                        # «ارسال رایگان» با رنگ تأکید
        self.assertIn('class="add-to-cart-form', html)                # مستقیم از نتایج جستجو قابل‌خرید است
        self.assertEqual(html.count("querySelectorAll('.add-to-cart-form')"), 1)

    def test_search_results_closed_states(self):
        Store.objects.filter(pk=self.store.pk).update(is_open=False)
        html = self.client.get(reverse('stores:store_list'), {'q': 'شیر'}).content.decode()
        self.assertIn('فروشگاه فعلاً سفارش نمی‌پذیرد', html)
        self.assertNotIn('class="add-to-cart-form', html)

    def test_add_to_cart_from_search_result_card_works(self):
        resp = self.client.post(reverse('cart:cart_add', args=[self.product.id]), {'quantity': 2},
                                HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(resp.json()['cart_count'], 1)


# ======================= دور دوم بازطراحی: هدر، تب‌ها، کارت فروشگاه، اعداد، آیکون‌ها =======================
EMOJI_RE = re.compile('[\U0001F300-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u23E9-\u23FA]')


def strip_noise(html):
    """کامنت‌های HTML و بلوک‌های اسکریپت/استایل جزو متن دیده‌شده نیستند."""
    html = re.sub(r'<!--.*?-->', '', html, flags=re.S)
    return re.sub(r'<(script|style)\b.*?</\1>', '', html, flags=re.S)


class HeaderStyleTests(BaseCase):
    def test_nav_links_are_ghost_with_hover_border_and_fill(self):
        css = read_css()
        self.assertNotIn('fm-nav-link--solid', css)
        self.assertNotIn('fm-nav-link--outline', css)
        hover = re.search(r'\.fm-nav-link:hover[^{]*\{([^}]*)\}', css).group(1)
        self.assertIn('background: var(--fm-primary-soft)', hover)       # رنگ سبز داخل کادر
        self.assertIn('border-color: rgba(var(--fm-primary-rgb)', hover)  # کادر فقط موقع hover
        base = re.search(r'\.fm-nav-link \{([^}]*)\}', css).group(1)
        self.assertIn('border: 1.5px solid transparent', base)           # بدون کادر در حالت عادی
        self.assertIn('background: transparent', base)

    def test_login_button_same_class_as_cart_button(self):
        html = self.client.get(reverse('stores:store_list')).content.decode()
        nav = html[html.index('id="fm-navbar"'):html.index('</nav>')]
        self.assertNotIn('--solid', nav)
        self.assertNotIn('--outline', nav)
        login = re.search(r'<a href="[^"]*login[^"]*" class="([^"]*)"', nav).group(1)
        cart = re.search(r'<a href="[^"]*cart[^"]*" class="([^"]*)"', nav).group(1)
        self.assertTrue(login.startswith('fm-nav-link'))
        self.assertTrue(cart.startswith('fm-nav-link'))
        self.assertNotIn('btn', login.split())            # کلاس دکمه‌ی پرشده ندارد (fm-nav-btn فقط اندازه است)

    def test_store_button_has_no_outline_class(self):
        self.client.force_login(self.owner)
        html = self.client.get(reverse('stores:store_list')).content.decode()
        nav = html[html.index('id="fm-navbar"'):html.index('</nav>')]
        panel = re.search(r'<a href="[^"]*dashboard[^"]*" class="([^"]*)"', nav).group(1)
        self.assertNotIn('outline', panel)

    def test_placeholder_lighter_than_before(self):
        css = read_css()
        self.assertIn('.fm-search input::placeholder { color: #7C8794; font-weight: 600; opacity: 1; }', css)


class ProfileStoreButtonTests(BaseCase):
    def profile(self, user):
        self.client.force_login(user)
        return self.client.get(reverse('accounts:profile')).content.decode()

    def test_approved_store_owner_has_no_panel_button_in_profile(self):
        html = self.profile(self.owner)
        body = html[html.index('</nav>'):]                  # خودِ صفحه؛ دکمه‌ی هدر جداست
        self.assertNotIn('ورود به پنل فروشگاه من', body)

    def test_pending_store_keeps_a_way_in(self):
        Store.objects.filter(pk=self.store.pk).update(is_active=False)
        html = self.profile(self.owner)
        self.assertIn('ورود به پنل مدیریت ' + self.store.name + ' (در انتظار تأیید)', html)
        self.assertIn('در انتظار تأیید', html)

    def test_user_without_store_sees_create_button(self):
        html = self.profile(self.buyer)
        self.assertIn('ثبت نام فروشگاه من', html)
        self.assertNotIn('ورود به پنل فروشگاه من', html[html.index('</nav>'):])

    def test_header_still_has_panel_button_for_approved_owner(self):
        self.client.force_login(self.owner)
        html = self.client.get(reverse('accounts:profile')).content.decode()
        nav = html[html.index('id="fm-navbar"'):html.index('</nav>')]
        self.assertIn('ورود به پنل فروشگاه من', nav)


class LocationTabsTests(LocationBase):
    def bar(self, **params):
        html = self.client.get(reverse('stores:store_list'), params).content.decode()
        return html[html.index('class="bg-white shadow-sm rounded-4 p-3 mb-4"'):html.index('id="locationModal"')]

    def test_all_three_buttons_use_same_tab_style(self):
        bar = self.bar()
        self.assertEqual(bar.count('class="fm-tab'), 3)
        self.assertNotIn('btn-success', bar)
        self.assertNotIn('btn-primary', bar)

    def test_inactive_buttons_are_white_active_ones_green(self):
        bar = self.bar()
        self.assertIn('class="fm-tab is-active"><i class="bi bi-list-ul"></i> لیست', bar)   # صفحه‌ی فعلی
        self.assertIn('class="fm-tab"><i class="bi bi-map"></i> نقشه', bar)                  # انتخاب‌نشده: سفید
        self.assertRegex(bar, r'class="fm-tab"[^>]*data-bs-toggle="modal"')                   # بدون موقعیت: سفید
        self.choose_home()
        bar = self.bar()
        self.assertRegex(bar, r'class="fm-tab is-active"[^>]*data-bs-toggle="modal"')         # موقعیت انتخاب شد: سبز

    def test_css_makes_hover_and_press_green(self):
        css = read_css()
        rule = re.search(r'\.fm-tab:hover[^{]*\{([^}]*)\}', css).group(1)
        self.assertIn('background: var(--fm-primary)', rule)
        self.assertIn(':active', re.search(r'(\.fm-tab:hover[^{]*)\{', css).group(1))
        self.assertIn('.fm-tab.is-active', css)
        base = re.search(r'\.fm-tab \{([^}]*)\}', css).group(1)
        self.assertIn('background: #fff', base)


class NoEmojiTests(CheckoutDeliveryBase):
    """همه‌ی ایموجی‌های قدیمی با آیکون جایگزین شده‌اند (به‌جز لوگوی 😊/😉 که خواسته‌ی خود صاحب سایت است)."""

    def visible(self, html):
        return strip_noise(html).replace('😊', '').replace('😉', '')

    def test_no_emoji_on_customer_pages(self):
        Product.objects.filter(pk=self.product.pk).update(image='')
        self.client.post(reverse('cart:cart_add', args=[self.product.id]), {'quantity': 1})
        self.checkout(saved_address=self.home.pk)
        order = Order.objects.get()
        urls = [
            reverse('stores:store_list'), reverse('stores:store_list') + '?q=شیر', reverse('stores:store_map'),
            reverse('stores:store_detail', args=[self.store.slug]), reverse('stores:product_detail', args=[self.product.id]),
            reverse('cart:cart_detail'), reverse('orders:order_create'), reverse('orders:my_orders'),
            reverse('orders:order_detail', args=[order.id]), reverse('accounts:profile'),
        ]
        with self.settings(PAYMENT_SIMULATION=True):
            urls += [reverse('orders:simulate_payment', args=[order.id])]
            for url in urls:
                html = self.client.get(url).content.decode()
                found = EMOJI_RE.findall(self.visible(html))
                self.assertEqual(found, [], url)

    def test_no_emoji_on_vendor_pages_and_failed_payment(self):
        self.checkout(saved_address=self.home.pk)
        order = Order.objects.get()
        finalize_payment(order)
        vo = order.vendor_orders.get()
        self.client.force_login(self.owner)
        urls = [reverse('stores:vendor_dashboard'), reverse('stores:store_edit'),
                reverse('orders:vendor_order_list', args=[self.store.slug]),
                reverse('orders:vendor_order_detail', args=[vo.id])]
        for url in urls:
            html = self.client.get(url).content.decode()
            self.assertEqual(EMOJI_RE.findall(self.visible(html)), [], url)
        self.client.force_login(self.buyer)
        with self.settings(PAYMENT_SIMULATION=True):
            self.client.post(reverse('cart:cart_add', args=[self.product.id]), {'quantity': 1})
            self.checkout(saved_address=self.home.pk)
            pending = Order.objects.exclude(pk=order.pk).get()
            html = self.client.post(reverse('orders:simulate_payment', args=[pending.id]), {'action': 'cancel'}).content.decode()
            self.assertEqual(EMOJI_RE.findall(self.visible(html)), [])

    def test_no_emoji_in_python_labels(self):
        for key, (label, *_rest) in VendorOrder.ACTION_UI.items():
            self.assertEqual(EMOJI_RE.findall(label), [], key)

    def test_icons_are_bootstrap_icons(self):
        self.client.force_login(self.owner)
        html = self.client.get(reverse('stores:store_list')).content.decode()
        self.assertIn('bi bi-', html)

    def test_logo_emoji_kept(self):
        html = self.client.get(reverse('stores:store_list')).content.decode()
        self.assertIn('😊', html)
        self.assertIn('😉', html)

    def test_vendor_status_buttons_have_icons(self):
        self.checkout(saved_address=self.home.pk)
        order = Order.objects.get()
        finalize_payment(order)
        vo = order.vendor_orders.get()
        self.client.force_login(self.owner)
        html = self.client.get(reverse('orders:vendor_order_detail', args=[vo.id])).content.decode()
        self.assertIn('<i class="bi bi-search"></i> بررسی شد', html)
        self.assertIn('bi-x-circle-fill', html)


class UnifiedNumbersTests(CheckoutDeliveryBase):
    def setUp(self):
        super().setUp()
        Product.objects.filter(pk=self.product.pk).update(price=1250000, stock=9)
        Store.objects.filter(pk=self.store.pk).update(
            min_order_amount=Decimal(500000), delivery_base_fee=Decimal(35000),
            delivery_fee_per_km=Decimal(10000), free_delivery_threshold=Decimal(3500000),
        )
        self.client.post(reverse('cart:cart_add', args=[self.product.id]), {'quantity': 1})

    def assert_clean(self, html, *shown):
        text = strip_noise(html)
        for value in shown:
            self.assertIn(value, text)
        # هیچ عدد چهاررقمی یا بیشتر بدون جداکننده، و هیچ جداکننده‌ی لاتین (,)، در متن دیده‌شده نیست
        visible = re.sub(r'<[^>]+>', ' ', text)
        self.assertNotRegex(visible, r'(?<![0-9])(?!09[0-9]{9})[0-9]{4,}')      # ارقام لاتینِ بلند ممنوع (موبایل مستثناست)
        self.assertNotRegex(visible, r'[0-9],[0-9]{3}')                       # جداکننده‌ی لاتین ممنوع

    def test_store_list_and_store_page(self):
        self.assert_clean(self.client.get(reverse('stores:store_list')).content.decode(), '۵۰۰٬۰۰۰')
        html = self.client.get(reverse('stores:store_detail', args=[self.store.slug])).content.decode()
        self.assert_clean(html, '۱٬۲۵۰٬۰۰۰', '۳۵٬۰۰۰', '۳٬۵۰۰٬۰۰۰')

    def test_product_page_price_has_separator(self):
        html = self.client.get(reverse('stores:product_detail', args=[self.product.id])).content.decode()
        self.assertIn('۱٬۲۵۰٬۰۰۰', html)
        self.assertNotIn('1250000', strip_noise(html))

    def test_cart_checkout_and_payment(self):
        total_items = 2 * 1250000                      # fixture یک واحد و setUp این کلاس یک واحد دیگر اضافه کرده است
        html = self.client.get(reverse('cart:cart_detail')).content.decode()
        self.assert_clean(html, fm(1250000), fm(total_items))
        html = self.client.get(reverse('orders:order_create')).content.decode()
        self.assert_clean(html, fm(total_items))
        self.checkout(saved_address=self.home.pk)
        order = Order.objects.get()
        with self.settings(PAYMENT_SIMULATION=True):
            html = self.client.get(reverse('orders:simulate_payment', args=[order.id])).content.decode()
        self.assert_clean(html, fm(order.get_total_cost()), fm(order.get_items_cost()))
        finalize_payment(order)
        for url in (reverse('orders:order_detail', args=[order.id]), reverse('orders:my_orders')):
            self.assert_clean(self.client.get(url).content.decode(), fm(order.get_total_cost()))

    def test_checkout_error_messages_use_same_format(self):
        Store.objects.filter(pk=self.store.pk).update(min_order_amount=Decimal(9000000))
        resp = self.checkout(saved_address=self.home.pk)
        self.assertContains(resp, '۹٬۰۰۰٬۰۰۰ تومان')
        self.assertNotContains(resp, '9,000,000')

    def test_vendor_pages(self):
        self.checkout(saved_address=self.home.pk)
        order = Order.objects.get()
        finalize_payment(order)
        vo = order.vendor_orders.get()
        self.client.force_login(self.owner)
        self.assert_clean(self.client.get(reverse('stores:vendor_dashboard')).content.decode(), '۱٬۲۵۰٬۰۰۰')
        self.assert_clean(self.client.get(reverse('orders:vendor_order_list', args=[self.store.slug])).content.decode(), fm(vo.get_total_cost()))
        self.assert_clean(self.client.get(reverse('orders:vendor_order_detail', args=[vo.id])).content.decode(), fm(vo.get_total_cost()))

    def test_single_formatter(self):
        self.assertEqual(fm(0), '۰')
        self.assertEqual(fm(999), '۹۹۹')
        self.assertEqual(fm(1000), '۱٬۰۰۰')
        self.assertEqual(fm(Decimal('2500000')), '۲٬۵۰۰٬۰۰۰')
        self.assertEqual(fm(1234.6), '۱٬۲۳۵')


class DeliveryChipsTests(BaseCase):
    def test_free(self):
        chips = Store(delivery_mode='free').delivery_chips
        self.assertEqual([(c['text'], c['kind']) for c in chips], [('ارسال رایگان', 'accent')])

    def test_paid_variants_are_short(self):
        s = Store(delivery_mode='paid', delivery_base_fee=Decimal(35000), delivery_fee_per_km=Decimal(10000),
                  free_delivery_threshold=Decimal(1000000), delivery_radius_km=Decimal('2.0'))
        chips = s.delivery_chips
        self.assertEqual([c['text'] for c in chips], ['ارسال از ۳۵٬۰۰۰ تومان', 'رایگان بالای ۱٬۰۰۰٬۰۰۰', 'شعاع ۲ کیلومتر'])
        self.assertEqual([c['kind'] for c in chips], ['', 'accent', ''])
        self.assertTrue(all(len(c['text']) <= 28 for c in chips))
        self.assertIn('۱۰٬۰۰۰', chips[0]['title'])                      # توضیح هزینه‌ی کیلومتری در راهنما (tooltip)

    def test_base_only_and_per_km_only(self):
        self.assertEqual(Store(delivery_mode='paid', delivery_base_fee=Decimal(8000)).delivery_chips[0]['text'], 'ارسال ۸٬۰۰۰ تومان')
        only_km = Store(delivery_mode='paid', delivery_fee_per_km=Decimal(2000)).delivery_chips[0]['text']
        self.assertEqual(only_km, 'ارسال: هر کیلومتر ۲٬۰۰۰ تومان')

    def test_no_threshold_no_free_chip(self):
        chips = Store(delivery_mode='paid', delivery_base_fee=Decimal(8000)).delivery_chips
        self.assertFalse([c for c in chips if c['kind'] == 'accent'])

    def test_radius_text_formats(self):
        self.assertEqual(Store(delivery_radius_km=Decimal('2.5')).radius_text, '۲٫۵')
        self.assertEqual(Store().radius_text, '')


class StoreCardTests(LocationBase):
    def card_html(self):
        return self.client.get(reverse('stores:store_list')).content.decode()

    def test_whole_card_clickable_with_rounded_outline_button(self):
        html = self.card_html()
        self.assertIn('class="fm-store"', html)
        self.assertIn('class="fm-btn-outline stretched-link"', html)
        self.assertIn('ورود به فروشگاه', html)
        css = read_css()
        base = re.search(r'\.fm-btn-outline \{([^}]*)\}', css).group(1)
        self.assertIn('border-radius: 999px', base)
        self.assertIn('background: #fff', base)
        self.assertIn('.fm-btn-outline:hover { background: var(--fm-primary)', css)
        self.assertIn('.fm-store:hover .fm-btn-outline', css)                   # با رفتن موس روی کل کارت هم سبز می‌شود
        self.assertIn('.fm-store {\n    position: relative;', css)               # لازمه‌ی stretched-link

    def test_card_shows_short_chips_not_long_sentence(self):
        Store.objects.filter(pk=self.near.pk).update(
            delivery_mode='paid', delivery_base_fee=Decimal(35000), delivery_fee_per_km=Decimal(10000),
            free_delivery_threshold=Decimal(1000000), delivery_radius_km=Decimal('2.0'))
        html = self.card_html()
        self.assertIn('ارسال از ۳۵٬۰۰۰ تومان', html)
        self.assertIn('رایگان بالای ۱٬۰۰۰٬۰۰۰', html)
        self.assertIn('شعاع ۲ کیلومتر', html)
        self.assertNotIn('هزینه‌ی ارسال از', html)
        self.assertNotIn('(رایگان برای خرید بالای', html)

    def test_card_status_hours_distance_and_range(self):
        Store.objects.filter(pk=self.near.pk).update(delivery_radius_km=Decimal('0.1'))
        self.choose_home()
        html = self.card_html()
        self.assertIn('باز است', html)
        self.assertIn('۲۴ ساعته', html)
        self.assertIn('به موقعیت شما ارسال نمی‌کند', html)
        self.assertIn('حداقل سفارش', html)

    def test_closed_card(self):
        Store.objects.filter(pk=self.near.pk).update(is_open=False)
        self.assertIn('بسته است', self.card_html())

    def test_stores_without_logo_get_icon(self):
        self.assertIn('bi bi-shop', self.card_html())

    def test_grid_class(self):
        self.assertIn('fm-grid fm-grid--stores', self.card_html())


class StorePageLayoutTests(BaseCase):
    def html(self):
        return self.client.get(reverse('stores:store_detail', args=[self.store.slug])).content.decode()

    def test_store_name_is_bigger_than_products_heading(self):
        css = read_css()
        name_size = float(re.search(r'\.fm-store-head__name \{[^}]*font-size: ([\d.]+)rem', css).group(1))
        html = self.html()
        self.assertIn('<h1 class="fm-store-head__name">', html)
        self.assertIn('<h2 class="h5 fw-bold">محصولات فروشگاه</h2>', html)
        self.assertGreater(name_size, 1.25)                           # h5 = ۱٫۲۵rem

    def test_search_sits_between_heading_and_back_link(self):
        html = self.html()
        head = html.index('محصولات فروشگاه</h2>')
        search = html.index('fm-search fm-search--inline')
        back = html.index('class="fm-back"', search)
        self.assertTrue(head < search < back)
        self.assertIn('placeholder="جستجوی محصول در این فروشگاه..."', html)

    def test_search_form_is_same_component_as_main_search(self):
        html = self.html()
        nav = html[html.index('id="fm-navbar"'):html.index('</nav>')]
        self.assertIn('class="fm-search"', nav)
        row = html[html.index('fm-section-head'):]
        self.assertIn('class="fm-search fm-search--inline"', row)
        self.assertIn('<i class="bi bi-search"></i>', row)

    def test_search_filters_products_in_this_store(self):
        Product.objects.create(store=self.store, name='نان تازه', price=500, stock=9, is_active=True)
        resp = self.client.get(reverse('stores:store_detail', args=[self.store.slug]), {'q': 'نان'})
        self.assertEqual([p.name for p in resp.context['products']], ['نان تازه'])
        self.assertContains(resp, 'لغو جستجو')

    def test_css_centers_inline_search(self):
        css = read_css()
        rule = re.search(r'\.fm-search--inline \{([^}]*)\}', css).group(1)
        self.assertIn('margin-inline: auto', rule)
        self.assertIn('max-width: 560px', rule)


class DashboardSearchRowTests(BaseCase):
    def test_search_between_heading_and_add_button(self):
        self.client.force_login(self.owner)
        html = self.client.get(reverse('stores:vendor_dashboard')).content.decode()
        head = html.index('<h4 class="fw-bold">محصولات فروشگاه</h4>')
        search = html.index('fm-search fm-search--inline', head)
        add = html.index('افزودن محصول جدید', search)
        self.assertTrue(head < search < add)
        self.assertIn('placeholder="جستجو در محصولات فروشگاه..."', html)
        self.assertIn('name="pq"', html)
        self.assertNotIn('btn-custom-green', html[head:head + 3000])

    def test_search_still_filters(self):
        Product.objects.create(store=self.store, name='نان', price=5, stock=2, is_active=True)
        self.client.force_login(self.owner)
        resp = self.client.get(reverse('stores:vendor_dashboard'), {'pq': 'نان'})
        self.assertEqual([p.name for p in resp.context['products']], ['نان'])


class ProductPageImageTests(BaseCase):
    def test_css_keeps_aspect_ratio_without_distortion(self):
        css = read_css()
        box = re.search(r'\.fm-pdp-media \{([^}]*)\}', css).group(1)
        self.assertIn('aspect-ratio: 1 / 1', box)
        img = re.search(r'\.fm-pdp-media img \{([^}]*)\}', css).group(1)
        self.assertIn('object-fit: contain', img)
        self.assertNotIn('max-height: 350px', css)

    def test_page_uses_the_media_box_not_fixed_height(self):
        html = self.client.get(reverse('stores:product_detail', args=[self.product.id])).content.decode()
        self.assertIn('class="fm-pdp-media"', html)
        self.assertNotIn('max-height: 350px', html)
        self.assertNotIn('height: 300px', strip_noise(html))

    def test_unit_is_larger_and_readable(self):
        css = read_css()
        pdp = re.search(r'\.fm-pdp-price \.unit \{([^}]*)\}', css).group(1)
        card = re.search(r'\.fm-product__price \.unit \{([^}]*)\}', css).group(1)
        self.assertIn('font-size: 1.1rem', pdp)
        self.assertIn('font-size: .9rem', card)
        self.assertIn('color: #4B5563', card)                          # تیره‌تر از قبل (خواناتر)
        self.assertNotIn('text-muted">/ ', self.client.get(reverse('stores:product_detail', args=[self.product.id])).content.decode())


class NoDefaultZeroTests(BaseCase):
    def test_new_product_form_has_empty_stock(self):
        self.client.force_login(self.owner)
        html = self.client.get(reverse('stores:add_product')).content.decode()
        tag = re.search(r'<input[^>]*name="stock"[^>]*>', html).group(0)
        self.assertNotIn('value="0"', tag)
        self.assertNotIn('value=', tag)

    def test_stock_is_required_for_new_product(self):
        from stores.forms import ProductForm
        form = ProductForm({'name': 'سیب', 'price': '1000'})
        self.assertFalse(form.is_valid())
        self.assertIn('stock', form.errors)

    def test_zero_stock_still_allowed_when_typed(self):
        from stores.forms import ProductForm
        cat = Category.objects.create(name='میوه', slug='fruit')
        form = ProductForm({'name': 'سیب', 'price': '1000', 'stock': '0', 'category': cat.pk})
        self.assertTrue(form.is_valid(), form.errors)

    def test_edit_product_keeps_real_value(self):
        Product.objects.filter(pk=self.product.pk).update(stock=0)
        self.client.force_login(self.owner)
        html = self.client.get(reverse('stores:product_edit', args=[self.product.id]) + f'?store={self.store.slug}').content.decode()
        self.assertRegex(re.search(r'<input[^>]*name="stock"[^>]*>', html).group(0), r'value="0"')

    def test_new_store_form_has_no_zero_defaults(self):
        self.client.force_login(User.objects.create_user('09127770002', password='pass12345!'))
        html = self.client.get(reverse('stores:store_register')).content.decode()
        for name in ('min_order_amount', 'delivery_base_fee', 'delivery_fee_per_km'):
            tag = re.search(rf'<input[^>]*name="{name}"[^>]*>', html).group(0)
            self.assertNotIn('value="0"', tag, name)


class BackLinksTests(BaseCase):
    def test_no_yellow_back_buttons_anywhere(self):
        order, vo = self.make_order()
        finalize_payment(order)
        self.client.force_login(self.owner)
        urls = [reverse('stores:store_list') + '?q=شیر', reverse('stores:store_map'),
                reverse('stores:store_detail', args=[self.store.slug]), reverse('cart:cart_detail'),
                reverse('stores:vendor_dashboard'), reverse('orders:vendor_order_list', args=[self.store.slug]),
                reverse('orders:vendor_order_detail', args=[vo.id]), reverse('accounts:profile')]
        self.client.force_login(self.buyer)
        urls += [reverse('orders:my_orders'), reverse('orders:order_detail', args=[order.id])]
        for url in urls:
            if url in (reverse('stores:vendor_dashboard'), reverse('orders:vendor_order_list', args=[self.store.slug]),
                       reverse('orders:vendor_order_detail', args=[vo.id])):
                self.client.force_login(self.owner)
            else:
                self.client.force_login(self.buyer if 'my-orders' in url or 'detail/' in url else self.owner)
            html = self.client.get(url).content.decode()
            self.assertNotRegex(html, r'btn[^"]*btn-warning[^"]*"[^>]*>\s*(?:<i[^>]*></i>)?\s*بازگشت', url)
            if 'بازگشت' in html:
                self.assertIn('class="fm-back"', html, url)

    def test_back_link_css(self):
        css = read_css()
        self.assertIn('.fm-back:hover { color: var(--fm-primary); }', css)
        self.assertIn('translateX(3px)', css)


class PaymentSuccessPageTests(CheckoutDeliveryBase):
    def test_success_page_has_no_emoji_and_uses_money_format(self):
        self.checkout(saved_address=self.home.pk)
        order = Order.objects.get()
        with self.settings(PAYMENT_SIMULATION=True):
            html = self.client.post(reverse('orders:simulate_payment', args=[order.id]), {'action': 'success'}).content.decode()
        text = strip_noise(html).replace('😊', '').replace('😉', '')
        self.assertEqual(EMOJI_RE.findall(text), [])
        self.assertNotRegex(re.sub(r'<[^>]+>', ' ', text), r'[0-9],[0-9]{3}')
        self.assertTrue(Order.objects.get(pk=order.pk).paid)


class StaffDashboardAccessTests(BaseCase):
    def test_staff_can_open_dashboard_but_cannot_manage_store(self):
        staff = User.objects.create_user("09120000112", password="pass12345!")
        StoreMembership.objects.create(
            store=self.store,
            user=staff,
            role=StoreMembership.Role.STAFF,
            is_active=True,
        )

        self.client.force_login(staff)
        response = self.client.get(
            reverse("stores:vendor_dashboard"),
            {"store": self.store.slug},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["current_membership"].role,
            StoreMembership.Role.STAFF,
        )
        self.assertFalse(response.context["can_manage_store"])
        self.assertContains(response, "مدیریت سفارش‌ها")
        self.assertNotContains(response, "ویرایش اطلاعات و ساعت کاری فروشگاه")
        self.assertNotContains(response, "محصولات فروشگاه")

    def test_staff_cannot_open_store_edit_view(self):
        staff = User.objects.create_user("09120000113", password="pass12345!")
        StoreMembership.objects.create(
            store=self.store,
            user=staff,
            role=StoreMembership.Role.STAFF,
            is_active=True,
        )

        self.client.force_login(staff)
        response = self.client.get(
            reverse("stores:store_edit"),
            {"store": self.store.slug},
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:profile"), response.url)


class PaymentCancellationConcurrencyTests(TransactionTestCase):
    """
    رقابت واقعی پرداخت و لغو با دو اتصال مستقل PostgreSQL.
    در هر اجرا فقط یکی از دو عملیات باید برنده شود.
    """

    def test_payment_and_cancellation_are_serialized(self):
        import queue
        import threading

        buyer = User.objects.create_user(
            '09120000881', password='pass12345!'
        )
        owner = User.objects.create_user(
            '09120000882', password='pass12345!'
        )
        vendor = Vendor.objects.create(user=owner, name=owner.mobile)
        store = Store.objects.create(
            vendor=vendor,
            name='فروشگاه هم‌زمانی',
            slug='concurrency-test-store',
            neighborhood='م',
            address='آدرس',
            phone_number='021',
            is_active=True,
        )
        StoreMembership.objects.create(
            store=store,
            user=owner,
            role=StoreMembership.Role.OWNER,
        )
        product = Product.objects.create(
            store=store,
            name='محصول آزمایشی',
            price=1000,
            stock=5,
            is_active=True,
        )
        order = Order.objects.create(
            user=buyer,
            first_name='a',
            last_name='b',
            phone_number='09121234567',
            address='x',
            paid=False,
        )
        vendor_order = VendorOrder.objects.create(
            order=order,
            store=store,
            status='pending',
        )
        OrderItem.objects.create(
            vendor_order=vendor_order,
            product=product,
            price=1000,
            quantity=2,
        )

        barrier = threading.Barrier(2)
        results = queue.Queue()

        def run_operation(operation):
            from django.db import close_old_connections, connection

            close_old_connections()
            try:
                # اتصال را در همین Thread باز و شناسه backend را ثبت می‌کنیم.
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_backend_pid()")
                    backend_pid = cursor.fetchone()[0]

                fresh_order = Order.objects.get(pk=order.pk)
                barrier.wait(timeout=15)

                if operation == 'payment':
                    try:
                        finalize_payment(fresh_order)
                        outcome = 'paid'
                    except PaymentError:
                        outcome = 'payment_error'
                else:
                    outcome = cancel_unpaid_order(fresh_order)

                results.put((operation, outcome, backend_pid, None))
            except BaseException as exc:
                results.put((
                    operation, None, None,
                    f'{type(exc).__name__}: {exc}',
                ))
            finally:
                close_old_connections()

        threads = [
            threading.Thread(target=run_operation, args=('payment',)),
            threading.Thread(target=run_operation, args=('cancel',)),
        ]

        for thread in threads:
            thread.start()

        for thread in threads:
            thread.join(timeout=45)

        self.assertFalse(
            any(thread.is_alive() for thread in threads),
            'رقابت هم‌زمان در مهلت ۴۵ ثانیه پایان نیافت.',
        )

        outcomes = {}
        backend_pids = set()

        for _ in range(2):
            operation, outcome, backend_pid, error = results.get(timeout=5)
            self.assertIsNone(error, f'{operation}: {error}')
            outcomes[operation] = outcome
            backend_pids.add(backend_pid)

        self.assertEqual(
            len(backend_pids), 2,
            'دو عملیات باید از دو اتصال مستقل PostgreSQL استفاده کنند.',
        )

        order.refresh_from_db()
        vendor_order.refresh_from_db()
        product.refresh_from_db()

        if outcomes['payment'] == 'paid':
            # پرداخت برنده شده؛ لغو باید سفارش پرداخت‌شده را دست‌نخورده بگذارد.
            self.assertFalse(outcomes['cancel'])
            self.assertTrue(order.paid)
            self.assertEqual(vendor_order.status, 'pending')
            self.assertEqual(product.stock, 3)
            self.assertEqual(vendor_order.status_logs.count(), 0)

        else:
            # لغو برنده شده؛ پرداخت باید به‌علت مرسوله لغوشده رد شود.
            self.assertEqual(outcomes['payment'], 'payment_error')
            self.assertTrue(outcomes['cancel'])
            self.assertFalse(order.paid)
            self.assertEqual(vendor_order.status, 'cancelled')
            self.assertEqual(product.stock, 5)
            self.assertEqual(vendor_order.status_logs.count(), 1)
