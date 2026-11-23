from django.contrib import admin
from django.db.models import Q
from django.core.exceptions import ValidationError

from accounts.validators import normalize_digits, normalize_mobile_e164
from django.utils.html import format_html, format_html_join

from common.jalali import format_jalali

from .models import Order, OrderItem, VendorOrder, VendorOrderStatusLog


def _person(user):
    """نام و شماره‌ی کاربر (نام‌کاربری = موبایل)."""
    if user is None:
        return '—'
    name = f'{user.first_name} {user.last_name}'.strip()
    return f'{name} ({user.username})' if name else user.username


class VendorOrderInline(admin.TabularInline):
    """مرسوله‌های هر سفارش (فقط نمایش)."""
    model = VendorOrder
    extra = 0
    can_delete = False
    fields = ('tracking', 'store', 'status', 'cancel_reason', 'deliver_at_opening', 'delivery_distance_km', 'delivery_fee', 'items_cost', 'total')
    readonly_fields = fields
    verbose_name = 'مرسوله فروشگاهی'
    verbose_name_plural = 'مرسوله‌های فروشگاهی (وضعیت هر فروشگاه)'

    def has_add_permission(self, request, obj=None):
        return False

    @admin.display(description='کد رهگیری')
    def tracking(self, obj):
        return obj.tracking_code

    @admin.display(description='جمع کالاها (تومان)')
    def items_cost(self, obj):
        return obj.get_items_cost()

    @admin.display(description='جمع مرسوله (تومان)')
    def total(self, obj):
        return obj.get_total_cost()


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    """
    سفارشات کاربران: جزئیات کامل هر سفارش مادر. عمداً فقط‌خواندنی است؛ تغییر وضعیت فقط توسط
    فروشنده از پنل فروشگاه انجام می‌شود (تا برگشت موجودی و تاریخچه‌ی وضعیت درست بماند).
    """
    list_display = (
        'order_number', 'created_jalali', 'orderer', 'recipient', 'phone_number', 'address_label',
        'stores', 'paid', 'items_cost', 'delivery_cost', 'total', 'statuses',
    )
    list_display_links = ('order_number',)
    list_filter = ('paid', 'vendor_orders__status', 'created')
    ordering = ('-created',)
    list_per_page = 30
    inlines = [VendorOrderInline]
    fieldsets = (
        ('اطلاعات سفارش', {'fields': ('order_number', 'created_jalali', 'paid', 'tracking_codes')}),
        ('سفارش‌دهنده (صاحب حساب)', {'fields': ('orderer_name', 'orderer_phone')}),
        ('تحویل‌گیرنده', {'fields': ('first_name', 'last_name', 'phone_number', 'address_title', 'address', 'map_link')}),
        ('مبالغ', {'fields': ('items_cost', 'delivery_cost', 'total')}),
        ('اقلام خریداری‌شده به تفکیک فروشگاه', {'fields': ('items_detail',)}),
    )
    readonly_fields = (
        'order_number', 'created_jalali', 'paid', 'tracking_codes', 'orderer_name', 'orderer_phone',
        'first_name', 'last_name', 'phone_number', 'address_title', 'address', 'map_link',
        'items_cost', 'delivery_cost', 'total', 'items_detail',
    )

    def get_queryset(self, request):
        return (
            super().get_queryset(request)
            .select_related('user')
            .prefetch_related('vendor_orders__store', 'vendor_orders__items__product__category')
        )

    # --- دسترسی: فقط مشاهده؛ حذف فقط برای ابرکاربر ---
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    # --- جستجو: شماره‌ی سفارش، کد رهگیری (۱۲/۰۰۱)، نام/موبایل/آدرس، فروشگاه، کالا ---
    search_help_text = 'شماره‌ی سفارش، کد رهگیری، نام یا موبایل سفارش‌دهنده/گیرنده، آدرس، نام فروشگاه یا کالا'

    def get_search_results(self, request, queryset, search_term):
        term = normalize_digits((search_term or '').strip())
        if not term:
            return queryset, False
        try:
            mobile_term = normalize_mobile_e164(term)
        except ValidationError:
            mobile_term = None
        head = term.split('/')[0].strip()
        if '/' in term and head.isdigit() and len(head) <= 12:          # کد رهگیری مثل «12/001»
            return queryset.filter(id=int(head)), False
        q = Q()
        if term.isdigit() and len(term) <= 12:                          # شماره سفارش
            q |= Q(id=int(term))
        for lookup in (
            'first_name', 'last_name', 'phone_number', 'address', 'address_title',
            'user__mobile', 'user__first_name', 'user__last_name',
            'vendor_orders__store__name', 'vendor_orders__items__product__name',
        ):
            q |= Q(**{f'{lookup}__icontains': term})
        if mobile_term:
            q |= Q(user__mobile=mobile_term)
        return queryset.filter(q).distinct(), False

    # --- ستون‌ها و فیلدهای محاسباتی ---
    @admin.display(description='شماره سفارش', ordering='id')
    def order_number(self, obj):
        return obj.id

    @admin.display(description='تاریخ ثبت', ordering='created')
    def created_jalali(self, obj):
        return format_jalali(obj.created, with_time=True)

    @admin.display(description='سفارش‌دهنده')
    def orderer(self, obj):
        return _person(obj.user)

    @admin.display(description='نام سفارش‌دهنده')
    def orderer_name(self, obj):
        user = obj.user
        return f'{user.first_name} {user.last_name}'.strip() or '— (نام ثبت نشده)' if user else '—'

    @admin.display(description='موبایل سفارش‌دهنده')
    def orderer_phone(self, obj):
        return obj.user.username if obj.user else '—'

    @admin.display(description='تحویل‌گیرنده')
    def recipient(self, obj):
        return f'{obj.first_name} {obj.last_name}'.strip()

    @admin.display(description='آدرس')
    def address_label(self, obj):
        return obj.address_title or (obj.address[:40] + ('…' if len(obj.address) > 40 else ''))

    @admin.display(description='فروشگاه‌ها')
    def stores(self, obj):
        return '، '.join(v.store.name for v in obj.vendor_orders.all())

    @admin.display(description='کد(های) رهگیری')
    def tracking_codes(self, obj):
        return ' ، '.join(v.tracking_code for v in obj.vendor_orders.all()) or '—'

    @admin.display(description='جمع کالاها')
    def items_cost(self, obj):
        return obj.get_items_cost()

    @admin.display(description='هزینه‌ی ارسال')
    def delivery_cost(self, obj):
        return obj.get_delivery_cost()

    @admin.display(description='مبلغ کل (تومان)')
    def total(self, obj):
        return obj.get_total_cost()

    @admin.display(description='وضعیت مرسوله‌ها')
    def statuses(self, obj):
        return '، '.join(f'{v.store.name}: {v.get_status_display()}' for v in obj.vendor_orders.all())

    @admin.display(description='موقعیت تحویل روی نقشه')
    def map_link(self, obj):
        if not obj.has_location:
            return '— (ثبت نشده)'
        return format_html('<a href="{}" target="_blank" rel="noopener">مشاهده روی نقشه</a>', obj.map_url)

    @admin.display(description='اقلام')
    def items_detail(self, obj):
        blocks = []
        for v in obj.vendor_orders.all():
            rows = format_html_join(
                '',
                '<tr><td>{}</td><td>{} {}</td><td>{}</td><td>{}</td></tr>',
                (
                    (i.product.name, i.quantity, i.product.unit, i.price, i.get_cost())
                    for i in v.items.all()
                ),
            )
            blocks.append(format_html(
                '<div style="margin-bottom:18px"><strong>{}</strong> — کد رهگیری: {} — وضعیت: {}{}'
                '<table style="margin-top:6px"><thead><tr><th>کالا</th><th>تعداد</th><th>قیمت واحد</th><th>جمع</th></tr></thead>'
                '<tbody>{}</tbody></table>'
                '<div style="margin-top:4px">هزینه‌ی ارسال: {} تومان — جمع این فروشگاه: <strong>{}</strong> تومان</div></div>',
                v.store.name, v.tracking_code, v.get_status_display(),
                (' — ارسال در اولین ساعت کاری' if v.deliver_at_opening else '')
                + (f' — علت لغو: {v.cancel_reason}' if v.cancel_reason else ''),
                rows, v.delivery_fee, v.get_total_cost(),
            ))
        return format_html_join('', '{}', ((b,) for b in blocks)) if blocks else '—'


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    can_delete = False
    fields = ('product', 'quantity', 'price')
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


class StatusLogInline(admin.TabularInline):
    model = VendorOrderStatusLog
    extra = 0
    can_delete = False
    fields = ('created', 'from_status', 'to_status', 'changed_by')
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(VendorOrder)
class VendorOrderAdmin(admin.ModelAdmin):
    """مرسوله‌ی هر فروشگاه (فقط‌خواندنی)."""
    list_display = ('tracking_code', 'order', 'store', 'status', 'created_jalali', 'delivery_fee', 'total')
    list_filter = ('status', 'store')
    ordering = ('-created',)
    list_select_related = ('order', 'store')
    inlines = [OrderItemInline, StatusLogInline]

    def get_search_results(self, request, queryset, search_term):
        term = (search_term or '').strip()
        if not term:
            return queryset, False
        head = term.split('/')[0].strip()
        if '/' in term and head.isdigit() and len(head) <= 12:
            return queryset.filter(order_id=int(head)), False
        q = Q(store__name__icontains=term) | Q(order__phone_number__icontains=term)
        if term.isdigit() and len(term) <= 12:
            q |= Q(order_id=int(term))
        return queryset.filter(q), False

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    @admin.display(description='تاریخ ثبت', ordering='created')
    def created_jalali(self, obj):
        return format_jalali(obj.created, with_time=True)

    @admin.display(description='جمع مرسوله (تومان)')
    def total(self, obj):
        return obj.get_total_cost()
