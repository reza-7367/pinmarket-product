from django.db import models, transaction
from django.db.models import F
from stores.models import Store
from stores.models import Product
from django.conf import settings

class Order(models.Model):
    """سفارش مادر (کل سبد خرید کاربر به عنوان یک تراکنش واحد)"""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True, related_name='orders', verbose_name='کاربر')
    first_name = models.CharField(max_length=50, verbose_name='نام')
    last_name = models.CharField(max_length=50, verbose_name='نام خانوادگی')
    phone_number = models.CharField(max_length=15, verbose_name='شماره تماس')
    address = models.TextField(verbose_name='آدرس دقیق')
    
    created = models.DateTimeField(auto_now_add=True, verbose_name='تاریخ ثبت')
    paid = models.BooleanField(default=False, verbose_name='پرداخت شده')
    # عنوان آدرس انتخاب‌شده/ذخیره‌شده (منزل، محل کار، ...)؛ برای آدرس دستیِ ذخیره‌نشده خالی است
    address_title = models.CharField(max_length=30, blank=True, default='', verbose_name='عنوان آدرس')
    # نقطه‌ی تحویل روی نقشه (اختیاری) برای فروشنده/پیک
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True, verbose_name='عرض جغرافیایی تحویل')
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True, verbose_name='طول جغرافیایی تحویل')

    class Meta:
        ordering = ['-created']
        verbose_name = 'سفارش مادر'
        verbose_name_plural = 'سفارش‌های مادر'

    def __str__(self):
        return f'سفارش مادر شماره {self.id}'

    def get_items_cost(self):
        return sum(v.get_items_cost() for v in self.vendor_orders.all())

    def get_delivery_cost(self):
        return sum(v.delivery_fee for v in self.vendor_orders.all())

    def get_total_cost(self):
        # جمع کل قابل پرداخت: کالاها + هزینه‌ی ارسال همه‌ی مرسوله‌ها
        return sum(sub_order.get_total_cost() for sub_order in self.vendor_orders.all())

    @property
    def has_location(self):
        return self.latitude is not None and self.longitude is not None

    @property
    def map_url(self):
        if not self.has_location:
            return ''
        return f'https://www.openstreetmap.org/?mlat={self.latitude}&mlon={self.longitude}#map=17/{self.latitude}/{self.longitude}'


class VendorOrder(models.Model):
    """زیرسفارش / مرسوله اختصاصی هر فروشگاه"""
    order = models.ForeignKey(Order, related_name='vendor_orders', on_delete=models.CASCADE, verbose_name='سفارش مادر')
    store = models.ForeignKey(Store, related_name='vendor_orders', on_delete=models.CASCADE, verbose_name='فروشگاه')
    
    STATUS_CHOICES = (
        ('pending', 'در حال بررسی'),
        ('processing', 'در حال آماده‌سازی'),
        ('shipped', 'ارسال شده'),
        ('completed', 'تحویل داده شده'),
        ('cancelled', 'لغو شده'),
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending', verbose_name='وضعیت مرسوله')
    created = models.DateTimeField(auto_now_add=True, verbose_name='تاریخ ثبت') # اضافه شد
    # مشتری موقع ثبت سفارش قبول کرده که چون فروشگاه بسته بود، سفارش در اولین ساعت کاری ارسال شود
    deliver_at_opening = models.BooleanField(default=False, verbose_name='ارسال در اولین ساعت کاری')
    # هزینه‌ی ارسال این فروشگاه (در لحظه‌ی ثبت سفارش محاسبه و ثابت می‌شود) و فاصله‌ی تا مقصد
    delivery_fee = models.DecimalField(max_digits=10, decimal_places=0, default=0, verbose_name='هزینه‌ی ارسال')
    delivery_distance_km = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True, verbose_name='فاصله‌ی تا مقصد (کیلومتر)')

    class Meta:
        verbose_name = 'مرسوله فروشگاهی'
        verbose_name_plural = 'مرسوله‌های فروشگاهی'

    # گذارهای مجاز وضعیت (جلوگیری از پرش‌های بی‌معنی مثل «لغو شده» ← «تحویل داده شده»)
    # گردش وضعیت فقط رو به جلو است و برگشت به مرحله‌ی قبل وجود ندارد:
    # در حال بررسی ← در حال آماده‌سازی ← ارسال شده ← تحویل داده شده؛ «لغو» از هر مرحله‌ی غیرنهایی ممکن است
    # و نهایی است (لغو موجودی را به انبار برمی‌گرداند).
    ALLOWED_TRANSITIONS = {
        'pending': {'processing', 'cancelled'},
        'processing': {'shipped', 'cancelled'},
        'shipped': {'completed', 'cancelled'},
        'completed': set(),
        'cancelled': set(),
    }

    # علت‌های آماده‌ی لغو؛ علت نهایی به مشتری نمایش داده می‌شود
    CANCEL_REASONS = (
        ('out_of_stock', 'اتمام موجودی کالا'),
        ('store_closed', 'عدم امکان ارسال در این زمان (بسته بودن فروشگاه)'),
        ('out_of_range', 'آدرس خارج از محدوده‌ی ارسال فروشگاه'),
        ('unreachable', 'عدم دسترسی به مشتری یا آدرس نامعتبر'),
        ('customer_request', 'درخواست مشتری'),
        ('other', 'سایر موارد (توضیح دهید)'),
    )
    cancel_reason = models.CharField(max_length=300, blank=True, default='', verbose_name='علت لغو')

    # برچسب و ظاهر دکمه‌های صفحه‌ی جزئیات برای هر گذار: (برچسب، رنگ، نیازمند تأیید، برگشت به عقب؟)
    ACTION_UI = {
        ('pending', 'processing'): ('بررسی شد — شروع آماده‌سازی', 'btn-info', False, False),
        ('processing', 'shipped'): ('ارسال شد', 'btn-primary', False, False),
        ('shipped', 'completed'): ('تحویل داده شد', 'btn-success', False, False),
        ('pending', 'cancelled'): ('لغو مرسوله', 'btn-danger', True, False),
        ('processing', 'cancelled'): ('لغو مرسوله', 'btn-danger', True, False),
        ('shipped', 'cancelled'): ('لغو مرسوله', 'btn-danger', True, False),
    }

    TARGET_ICONS = {
        'processing': 'bi-search', 'shipped': 'bi-truck', 'completed': 'bi-box-seam', 'cancelled': 'bi-x-circle-fill',
    }

    def available_actions(self):
        """دکمه‌های مجازِ تغییر وضعیت از وضعیت فعلی (به ترتیب: جلو، بعد برگشت، بعد لغو)."""
        actions = []
        for target in self.ALLOWED_TRANSITIONS.get(self.status, ()):
            label, style, confirm, undo = self.ACTION_UI.get(
                (self.status, target), (dict(self.STATUS_CHOICES)[target], 'btn-secondary', True, False)
            )
            actions.append({'status': target, 'label': label, 'style': style, 'confirm': confirm, 'undo': undo,
                            'icon': self.TARGET_ICONS.get(target, 'bi-arrow-left-circle')})
        order = lambda a: (a['status'] == 'cancelled', a['undo'])
        return sorted(actions, key=order)

    @property
    def tracking_code(self):
        # بدون بارگذاری همه‌ی مرسوله‌ها: ترتیب این مرسوله میان مرسوله‌های همین سفارش
        index = self.order.vendor_orders.filter(id__lt=self.id).count() + 1
        return f"{self.order_id}/{index:03d}"

    def change_status(self, new_status, by=None, reason=''):
        """تغییر وضعیت اتمیک؛ وضعیت و پرداخت از رکوردهای قفل‌شده خوانده می‌شوند."""
        with transaction.atomic():
            # ترتیب قفل در کل چرخه سفارش: Order سپس VendorOrder سپس Product.
            locked_order = Order.objects.select_for_update().get(pk=self.order_id)
            current = VendorOrder.objects.select_for_update().get(pk=self.pk)

            if new_status == current.status:
                self.status = current.status
                self.cancel_reason = current.cancel_reason
                return True, ''

            if new_status not in self.ALLOWED_TRANSITIONS.get(current.status, set()):
                return False, 'این تغییر وضعیت مجاز نیست.'

            if new_status == 'cancelled' and locked_order.paid:
                quantities = {}
                for item in current.items.order_by('product_id', 'pk'):
                    quantities[item.product_id] = (
                        quantities.get(item.product_id, 0) + item.quantity
                    )

                # قفل و به‌روزرسانی محصولات با ترتیب ثابت برای کاهش احتمال deadlock.
                product_ids = sorted(quantities)
                list(
                    Product.objects.select_for_update()
                    .filter(pk__in=product_ids)
                    .order_by('pk')
                    .values_list('pk', flat=True)
                )
                for product_id in product_ids:
                    Product.objects.filter(pk=product_id).update(
                        stock=F('stock') + quantities[product_id]
                    )

            old_status = current.status
            current.status = new_status
            fields = ['status']
            if new_status == 'cancelled':
                current.cancel_reason = (reason or '')[:300]
                fields.append('cancel_reason')

            current.save(update_fields=fields)
            VendorOrderStatusLog.objects.create(
                vendor_order=current,
                from_status=old_status,
                to_status=new_status,
                changed_by=by if getattr(by, 'pk', None) else None,
            )

            # نمونه‌ای که متد از روی آن فراخوانی شده نیز تازه‌سازی شود.
            self.status = current.status
            self.cancel_reason = current.cancel_reason

        return True, ''

    def __str__(self):
        return f"مرسوله {self.tracking_code} - فروشگاه {self.store.name}"

    def get_items_cost(self):
        return sum(item.get_cost() for item in self.items.all())

    def get_total_cost(self):
        # کالاها + هزینه‌ی ارسال همین فروشگاه
        return self.get_items_cost() + self.delivery_fee


class OrderItem(models.Model):
    """آیتم‌های داخل هر مرسوله فروشگاهی"""
    vendor_order = models.ForeignKey(VendorOrder, related_name='items', on_delete=models.CASCADE, verbose_name='مرسوله فروشگاهی')
    product = models.ForeignKey(Product, related_name='order_items', on_delete=models.CASCADE, verbose_name='محصول')
    price = models.DecimalField(max_digits=10, decimal_places=0, verbose_name='قیمت واحد')
    quantity = models.PositiveIntegerField(default=1, verbose_name='تعداد')

    class Meta:
        verbose_name = 'آیتم سفارش'
        verbose_name_plural = 'آیتم‌های سفارش'

    def __str__(self):
        return str(self.id)

    def get_cost(self):
        return self.price * self.quantity


class VendorOrderStatusLog(models.Model):
    """تاریخچه‌ی تغییر وضعیت هر مرسوله (چه کسی، کی، از چه وضعیتی به چه وضعیتی)."""
    vendor_order = models.ForeignKey(VendorOrder, related_name='status_logs', on_delete=models.CASCADE, verbose_name='مرسوله')
    from_status = models.CharField(max_length=20, verbose_name='از وضعیت')
    to_status = models.CharField(max_length=20, verbose_name='به وضعیت')
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, verbose_name='تغییر داده توسط'
    )
    created = models.DateTimeField(auto_now_add=True, verbose_name='زمان')

    class Meta:
        ordering = ['created', 'id']
        verbose_name = 'تاریخچه‌ی وضعیت مرسوله'
        verbose_name_plural = 'تاریخچه‌ی وضعیت مرسوله‌ها'

    def __str__(self):
        return f'{self.vendor_order_id}: {self.from_status} → {self.to_status}'

    @property
    def from_display(self):
        return dict(VendorOrder.STATUS_CHOICES).get(self.from_status, self.from_status)

    @property
    def to_display(self):
        return dict(VendorOrder.STATUS_CHOICES).get(self.to_status, self.to_status)
