from django.db import transaction
from django.db.models import F

from stores.models import Product, Store

from .models import Order, OrderItem, VendorOrder


class PaymentError(Exception):
    """پرداخت نهایی نشد؛ product_ids محصولاتی‌اند که مشکل موجودی/فعال‌بودن دارند."""

    def __init__(self, message, product_ids=()):
        super().__init__(message)
        self.product_ids = list(product_ids)


def finalize_payment(order):
    """
    پرداخت اتمیک سفارش مادر.
    هیچ مرسوله لغوشده‌ای قابل پرداخت نیست و پرداخت جزئی پشتیبانی نمی‌شود.
    """
    with transaction.atomic():
        locked_order = Order.objects.select_for_update().get(pk=order.pk)

        # idempotency: اگر درخواست دیگری قبلاً پرداخت را نهایی کرده باشد.
        if locked_order.paid:
            order.refresh_from_db()
            return order

        vendor_orders = list(
            VendorOrder.objects.select_for_update()
            .filter(order_id=locked_order.pk)
            .order_by('pk')
        )

        if not vendor_orders:
            raise PaymentError('این سفارش هیچ مرسوله‌ی قابل پرداختی ندارد.')

        if any(vo.status == 'cancelled' for vo in vendor_orders):
            raise PaymentError(
                'این سفارش دارای مرسوله‌ی لغوشده است و پرداخت کل سفارش امکان‌پذیر نیست.'
            )

        vendor_order_ids = [vo.pk for vo in vendor_orders]
        items = list(
            OrderItem.objects.filter(vendor_order_id__in=vendor_order_ids)
            .order_by('product_id', 'pk')
        )

        quantities = {}
        for item in items:
            quantities[item.product_id] = (
                quantities.get(item.product_id, 0) + item.quantity
            )

        product_ids = sorted(quantities)
        store_ids = sorted({item.product.store_id for item in items})

        # ترتیب قفل منابع وابسته: Store سپس Product؛ هر دو با ترتیب pk.
        stores = {
            store.pk: store
            for store in Store.objects.select_for_update()
            .filter(pk__in=store_ids)
            .order_by('pk')
        }
        products = {
            product.pk: product
            for product in Product.objects.select_for_update()
            .filter(pk__in=product_ids)
            .order_by('pk')
        }

        # ابتدا همه‌ی کالاها و فروشگاه‌ها اعتبارسنجی می‌شوند.
        for item in items:
            product = products.get(item.product_id)
            store = stores.get(product.store_id) if product else None

            if (
                product is None
                or store is None
                or not product.is_active
                or not store.is_active
                or not store.is_open
            ):
                raise PaymentError(
                    f'محصول «{item.product.name}» دیگر قابل سفارش نیست.',
                    [item.product_id],
                )

        # موجودی هر محصول فقط یک‌بار و با شرط کافی بودن کسر می‌شود.
        for product_id in product_ids:
            quantity = quantities[product_id]
            updated = Product.objects.filter(
                pk=product_id,
                stock__gte=quantity,
            ).update(stock=F('stock') - quantity)

            if not updated:
                product = products[product_id]
                raise PaymentError(
                    f'متأسفانه محصول «{product.name}» در حین خرید شما به اتمام رسید '
                    'یا موجودی آن کافی نیست.',
                    [product_id],
                )

        # پرداخت تنها پس از اعتبارسنجی و کسر موفق همه‌ی موجودی‌ها ثبت می‌شود.
        locked_order.paid = True
        locked_order.save(update_fields=['paid'])

    order.refresh_from_db()
    return order


def cancel_unpaid_order(order, by=None, reason=''):
    """
    لغو امن همه‌ی مرسوله‌های سفارش پرداخت‌نشده.
    اگر پرداخت هم‌زمان قبلاً موفق شده باشد، هیچ مرسوله‌ای لغو نمی‌شود.
    """
    with transaction.atomic():
        locked_order = Order.objects.select_for_update().get(pk=order.pk)

        if locked_order.paid:
            return False

        vendor_orders = list(
            VendorOrder.objects.select_for_update()
            .filter(order_id=locked_order.pk)
            .order_by('pk')
        )

        for vendor_order in vendor_orders:
            vendor_order.change_status('cancelled', by=by, reason=reason)

    return True
