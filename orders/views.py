import math
from collections import defaultdict
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.core.exceptions import PermissionDenied
from django.views.decorators.http import require_POST
from django.shortcuts import get_object_or_404, redirect, render

from accounts.models import UserAddress
from accounts.validators import normalize_digits
from common.textrules import check_text
from cart.cart import Cart
from common.geo import in_iran
from common.jalali import format_money
from stores.delivery import compute_delivery
from stores.location import get_active_location
from stores.models import StoreMembership
from stores.permissions import (
    ALL_ROLES,
    get_store_membership_or_404,
    get_user_store_or_404,
)

from .forms import OrderCreateForm
from .models import Order, OrderItem, VendorOrder
from .services import PaymentError, cancel_unpaid_order, finalize_payment


def _min_order_errors(items):
    """حداقل مبلغ سفارش هر فروشگاه را بررسی می‌کند."""
    totals = defaultdict(Decimal)
    stores = {}
    for item in items:
        store = item['product'].store
        stores[store.id] = store
        totals[store.id] += item['total_price']
    errors = []
    for store_id, total in totals.items():
        store = stores[store_id]
        if store.min_order_amount and total < store.min_order_amount:
            errors.append(
                f'حداقل مبلغ سفارش از «{store.name}» {format_money(store.min_order_amount)} تومان است '
                f'(سبد شما از این فروشگاه {format_money(total)} تومان است).'
            )
    return errors


def _parse_point(lat_raw, lng_raw):
    try:
        lat, lng = float(lat_raw), float(lng_raw)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(lat) and math.isfinite(lng)) or not in_iran(lat, lng):
        return None
    return lat, lng


def _build_groups(items, point, post):
    """سبد را به تفکیک فروشگاه گروه‌بندی و شرایط ارسال/بسته‌بودن/حذف هر گروه را مشخص می‌کند."""
    groups, by_id = [], {}
    for item in items:
        store = item['product'].store
        group = by_id.get(store.id)
        if group is None:
            group = {'store': store, 'items': [], 'subtotal': Decimal(0)}
            by_id[store.id] = group
            groups.append(group)
        group['items'].append(item)
        group['subtotal'] += item['total_price']

    for g in groups:
        sid = g['store'].id
        g['calc'] = compute_delivery(g['store'], g['subtotal'], point)
        g['has_problem'] = any(i['problem'] for i in g['items'])
        out_of_range = g['calc']['out_of_range']
        g['closed'] = any(i['closed_now'] for i in g['items']) and not g['has_problem'] and not out_of_range
        g['closed_choice'] = post.get(f'closed_{sid}') if post is not None else None
        g['range_ack'] = post is not None and post.get(f'range_{sid}') == 'remove'
        g['excluded'] = (out_of_range and g['range_ack']) or (g['closed'] and g['closed_choice'] == 'remove')
        g['wait'] = g['closed'] and g['closed_choice'] == 'wait'
    return groups


@login_required
def order_create(request):
    cart = Cart(request)
    if not len(cart):
        return redirect('stores:store_list')

    items = list(cart)
    blocking = [i['problem'] for i in items if i['problem']]   # مشکل‌های غیرقابل‌چشم‌پوشی
    is_post = request.method == 'POST'
    recalc = is_post and request.POST.get('recalc') == '1'     # فقط محاسبه‌ی دوباره (مثلاً بعد از تغییر آدرس)
    submit = is_post and not recalc
    post = request.POST if is_post else None

    addresses = list(UserAddress.objects.filter(user=request.user).order_by('-is_default', '-created_at'))
    selected_address = request.POST.get('saved_address', '') if is_post else (str(addresses[0].pk) if addresses else '')
    selected = next((a for a in addresses if str(a.pk) == selected_address), None)

    # نقطه‌ی مقصد برای محاسبه‌ی فاصله و هزینه‌ی ارسال
    point, point_label = None, ''
    if selected is not None:
        if selected.latitude is not None and selected.longitude is not None:
            point, point_label = (float(selected.latitude), float(selected.longitude)), selected.title
    elif is_post:
        point = _parse_point(request.POST.get('latitude'), request.POST.get('longitude'))
        if point:
            point_label = 'نقطه‌ی انتخابی روی نقشه'

    groups = _build_groups(items, point, post)
    included = [g for g in groups if not g['excluded']]

    cart_errors = list(blocking)
    if submit:
        for g in groups:
            store, calc = g['store'], g['calc']
            if calc['out_of_range'] and not g['range_ack']:
                cart_errors.append(
                    f'«{store.name}» به این آدرس ارسال نمی‌کند (شعاع ارسال {float(store.delivery_radius_km):g} کیلومتر، '
                    f'فاصله‌ی شما {calc["distance_text"]}). حذف کالاهای این فروشگاه از سفارش را تأیید کنید یا آدرس دیگری انتخاب کنید.'
                )
            elif g['closed'] and g['closed_choice'] not in ('wait', 'remove'):
                cart_errors.append(
                    f'«{store.name}» الان بسته است؛ لطفاً مشخص کنید سفارش در اولین ساعت کاری ارسال شود یا این فروشگاه از سفارش حذف شود.'
                )
        for g in included:
            if g['calc']['needs_location']:
                cart_errors.append(
                    f'برای محاسبه‌ی هزینه‌ی ارسال «{g["store"].name}» موقعیت تحویل را روی نقشه مشخص کنید '
                    f'(آدرس ذخیره‌شده‌ی دارای موقعیت یا یک نقطه‌ی دلخواه).'
                )
        if not included and not cart_errors:
            cart_errors.append('همه‌ی کالاها از سفارش حذف شدند؛ حداقل از یک فروشگاه باید کالا داشته باشید.')

    if not blocking:
        min_groups = included if submit else groups
        cart_errors += _min_order_errors([i for g in min_groups for i in g['items']])

    if submit:
        form = OrderCreateForm(request.POST, user=request.user)
    elif recalc:
        form = OrderCreateForm(initial=request.POST.dict(), user=request.user)   # بدون نمایش خطا
    else:
        form = OrderCreateForm(user=request.user)

    if submit and form.is_valid() and not cart_errors:
        cd = form.cleaned_data
        with transaction.atomic():
            saved_choice = cd.get('saved_address')
            save_manual = bool(cd.get('save_address')) and saved_choice is None
            address_title = saved_choice.title if saved_choice else (cd.get('address_title') if save_manual else '')
            if save_manual:
                UserAddress.objects.create(
                    user=request.user,
                    title=cd['address_title'],
                    full_name=f"{cd['first_name']} {cd['last_name']}".strip(),
                    phone_number=cd['phone_number'],
                    province=cd['address_province'],
                    city=cd['address_city'],
                    address=cd['address'],
                    latitude=cd.get('latitude'),
                    longitude=cd.get('longitude'),
                    is_default=not addresses,      # اولین آدرس ذخیره‌شده، پیش‌فرض می‌شود
                )
            master_order = Order.objects.create(
                address_title=address_title,
                user=request.user,
                first_name=cd['first_name'],
                last_name=cd['last_name'],
                phone_number=cd['phone_number'],
                address=cd['address'],
                latitude=cd.get('latitude'),
                longitude=cd.get('longitude'),
                paid=False,
            )
            for g in included:
                distance = g['calc']['distance_km']
                vendor_order = VendorOrder.objects.create(
                    order=master_order,
                    store=g['store'],
                    status='pending',
                    deliver_at_opening=g['wait'],
                    delivery_fee=g['calc']['fee'],
                    delivery_distance_km=Decimal(str(round(distance, 2))) if distance is not None else None,
                )
                OrderItem.objects.bulk_create([
                    OrderItem(
                        vendor_order=vendor_order,
                        product=i['product'],
                        price=i['price'],  # قیمت لحظه‌ی ثبت سفارش، از دیتابیس
                        quantity=i['quantity'],
                    )
                    for i in g['items']
                ])
        # سفارش جدید جایگزین سفارش‌های پرداخت‌نشده‌ی قبلی می‌شود؛
        # تغییر وضعیت باید از مسیر مدل عبور کند تا تاریخچه نیز ثبت شود.
        with transaction.atomic():
            previous_orders = (
                VendorOrder.objects.filter(
                    order__user=request.user,
                    order__paid=False,
                    status='pending',
                )
                .exclude(order=master_order)
                .select_related('order')
                .order_by('order_id', 'pk')
            )
            for previous_order in previous_orders:
                previous_order.change_status('cancelled', by=request.user)
        return redirect('orders:simulate_payment', order_id=master_order.id)

    items_total = sum((g['subtotal'] for g in included), Decimal(0))
    delivery_total = sum((g['calc']['fee'] for g in included), Decimal(0))
    active = get_active_location(request)
    return render(request, 'orders/order/create.html', {
        'cart': cart,
        'form': form,
        'cart_errors': cart_errors,
        'addresses': addresses,
        'selected_address': selected_address,
        'groups': groups,
        'point': point,
        'point_label': point_label,
        'items_total': items_total,
        'delivery_total': delivery_total,
        'payable_total': items_total + delivery_total,
        # نقطه‌ای که مشتری هنگام گشت‌وگذار انتخاب کرده (برای دکمه‌ی «استفاده از موقعیت انتخاب‌شده»)
        'active_location': active if active and active.get('source') in ('map', 'gps') else None,
    })


@login_required
def simulate_payment(request, order_id):
    # شبیه‌ساز فقط در محیط توسعه فعال است؛ در تولید باید درگاه واقعی جایگزین شود
    if not settings.PAYMENT_SIMULATION:
        raise Http404()

    order = get_object_or_404(Order, id=order_id, user=request.user)

    if order.paid:
        return render(request, 'orders/order/created.html', {'order': order})

    vendor_orders = list(order.vendor_orders.all())
    if vendor_orders and all(v.status == 'cancelled' for v in vendor_orders):
        return render(request, 'orders/order/payment_failed.html', {
            'order': order, 'reason': 'order_cancelled',
        })

    if request.method == 'POST':
        if request.POST.get('action') == 'success':
            try:
                finalize_payment(order)
            except PaymentError as e:
                cart = Cart(request)
                products = {i.product_id: i.product for i in
                            OrderItem.objects.filter(vendor_order__order=order).select_related('product')}
                for pid in e.product_ids:
                    if pid in products:
                        cart.remove(products[pid])
                # پاک‌سازی فقط اگر سفارش هنوز پرداخت‌نشده باشد؛
                # درخواست پرداخت هم‌زمان ممکن است در این فاصله موفق شده باشد.
                cancelled = cancel_unpaid_order(order)
                if not cancelled:
                    order.refresh_from_db()
                    if order.paid:
                        for item in OrderItem.objects.filter(
                            vendor_order__order=order
                        ).select_related('product'):
                            cart.remove(item.product)
                        return render(request, 'orders/order/created.html', {'order': order})

                return render(request, 'orders/order/payment_failed.html', {
                    'order': order, 'reason': 'stock', 'error_message': str(e),
                })
            # فقط کالاهای خریداری‌شده از سبد برداشته می‌شود (کالاهای حذف‌شده از سفارش در سبد می‌مانند)
            cart = Cart(request)
            for item in OrderItem.objects.filter(vendor_order__order=order).select_related('product'):
                cart.remove(item.product)
            return render(request, 'orders/order/created.html', {'order': order})

        # انصراف از پرداخت: سفارش و سبد خرید دست‌نخورده می‌مانند و مشتری می‌تواند دوباره تلاش کند
        return render(request, 'orders/order/payment_failed.html', {
            'order': order, 'reason': 'user_cancel',
        })

    return render(request, 'orders/order/payment_gateway.html', {'order': order})


@login_required(login_url='accounts:login')
def order_track(request):
    order = None
    raw = (request.GET.get('order_id') or '').strip()
    if raw.isdigit():
        # فقط سفارش‌های خود کاربر؛ حدس‌زدن شماره سفارش دیگران اطلاعاتی نشان نمی‌دهد
        order = Order.objects.filter(id=int(raw), user=request.user).first()
    return render(request, 'orders/order/track.html', {'order': order})


@login_required(login_url='accounts:login')
def my_orders(request):
    # سفارش‌هایی که هرگز پرداخت نشده‌اند و لغو شده‌اند دیگر کاربردی ندارند و نمایش داده نمی‌شوند
    orders = (
        Order.objects.filter(user=request.user)
        .exclude(paid=False, vendor_orders__status='cancelled')
        .order_by('-created')
        .distinct()
        .prefetch_related('vendor_orders__store', 'vendor_orders__items')
    )
    return render(request, 'orders/order/my_orders.html', {'orders': orders})


VENDOR_SECTIONS = (
    # (کلید، عنوان، وضعیت‌ها، آیکون، رنگ)
    ('pending', 'در حال بررسی', ('pending',), 'fa-search', 'warning'),
    ('processing', 'در حال آماده‌سازی', ('processing',), 'fa-box-open', 'info'),
    ('shipped', 'ارسال شده', ('shipped',), 'fa-truck', 'primary'),
    ('completed', 'تحویل داده شده', ('completed',), 'fa-check-circle', 'success'),
    ('cancelled', 'لغو شده', ('cancelled',), 'fa-times-circle', 'danger'),
)


def _parse_order_number(raw):
    """«12» یا کد رهگیری «12/001» را به شماره‌ی سفارش مادر تبدیل می‌کند؛ نامعتبر = None."""
    raw = normalize_digits(raw).replace('٫', '/').strip()
    head = raw.split('/')[0].strip()
    return int(head) if head.isdigit() else None


@login_required
def vendor_order_list(request, store_slug):
    store = get_user_store_or_404(request.user, store_slug, roles=ALL_ROLES)

    # فقط سفارش‌های پرداخت‌شده برای فروشنده نمایش داده می‌شوند
    qs = (
        VendorOrder.objects.filter(store=store, order__paid=True)
        .select_related('order', 'order__user', 'store')
        .prefetch_related('items')
        .order_by('-created')
    )
    query = (request.GET.get('q') or '').strip()
    invalid_query = False
    if query:
        number = _parse_order_number(query)
        if number is None:
            invalid_query = True
            qs = qs.none()
        else:
            qs = qs.filter(order_id=number)

    rows = list(qs)
    sections = []
    for key, title, statuses, icon, color in VENDOR_SECTIONS:
        items = [v for v in rows if v.status in statuses]
        sections.append({'key': key, 'title': title, 'icon': icon, 'color': color, 'orders': items})

    return render(request, 'orders/order/vendor_orders.html', {
        'store': store,
        'sections': sections,
        'total_count': len(rows),
        'query': query,
        'invalid_query': invalid_query,
    })


@login_required
def order_detail(request, order_id):
    order = get_object_or_404(Order, id=order_id)

    if order.user_id == request.user.id:
        return render(request, 'orders/order/order_detail.html', {'order': order})

    # فروشنده فقط مرسوله‌ی خودش را می‌بیند، نه کل سفارش مادر (که اقلام فروشگاه‌های دیگر را هم دارد)
    mine = order.vendor_orders.filter(
        store__memberships__user=request.user,
        store__memberships__is_active=True,
        order__paid=True,
    ).filter(
        Q(store__memberships__role__in=(
            StoreMembership.Role.MANAGER,
            StoreMembership.Role.STAFF,
        ))
        | Q(
            store__memberships__role=StoreMembership.Role.OWNER,
            store__vendor__user_id=request.user.pk,
        )
    ).distinct().first()
    if mine:
        return redirect('orders:vendor_order_detail', vendor_order_id=mine.id)
    raise Http404()


def _cancel_reason_from_post(post):
    """علت لغو (انتخاب آماده + توضیح اختیاری) را می‌خواند؛ (متن، خطا) برمی‌گرداند. علت به مشتری نمایش داده می‌شود."""
    labels = dict(VendorOrder.CANCEL_REASONS)
    choice = post.get('reason_choice', '')
    if choice not in labels:
        return None, 'برای لغو مرسوله، علت لغو را انتخاب کنید.'
    extra = (post.get('reason_text') or '').strip()
    if extra:
        extra, error = check_text(extra, 'mixed', 3, 200)
        if error:
            return None, f'توضیح علت لغو: {error}'
    if choice == 'other' and not extra:
        return None, 'برای «سایر موارد» علت لغو را بنویسید.'
    base = '' if choice == 'other' else labels[choice]
    return (f'{base} — {extra}' if base and extra else (base or extra)), None


def _own_paid_vendor_order(request, vendor_order_id):
    vendor_order = get_object_or_404(
        VendorOrder.objects.select_related('order', 'order__user', 'store'),
        id=vendor_order_id,
        order__paid=True,
    )
    # عضویت OWNER فقط در صورت تطبیق مالک واقعی Vendor معتبر است.
    get_store_membership_or_404(
        request.user,
        vendor_order.store,
        roles=ALL_ROLES,
    )
    return vendor_order


def _has_cancel_permission(user, store):
    """فقط MANAGER و OWNER واقعی اجازه لغو مرسوله دارند."""
    return store.memberships.filter(
        user=user,
        is_active=True,
    ).filter(
        Q(role=StoreMembership.Role.MANAGER)
        | Q(
            role=StoreMembership.Role.OWNER,
            store__vendor__user_id=user.pk,
        )
    ).exists()


@login_required
def vendor_order_detail(request, vendor_order_id):
    vendor_order = _own_paid_vendor_order(request, vendor_order_id)
    can_cancel = _has_cancel_permission(request.user, vendor_order.store)

    return render(request, 'orders/order/vendor_order_detail.html', {
        'vendor_order': vendor_order,
        'actions': vendor_order.available_actions(),
        'cancel_reasons': VendorOrder.CANCEL_REASONS,
        'status_logs': vendor_order.status_logs.select_related('changed_by'),
        'can_cancel': can_cancel,
    })


@login_required
@require_POST
def vendor_order_status(request, vendor_order_id):
    """تغییر وضعیت مرسوله (فقط از صفحه‌ی جزئیات)؛ گذارهای مجاز در VendorOrder.ALLOWED_TRANSITIONS."""
    vendor_order = _own_paid_vendor_order(request, vendor_order_id)
    new_status = request.POST.get('status', '')
    reason = ''
    if new_status not in dict(VendorOrder.STATUS_CHOICES):
        messages.error(request, 'وضعیت نامعتبر است.')
    elif new_status == 'cancelled':
        can_cancel = _has_cancel_permission(request.user, vendor_order.store)
        if not can_cancel:
            raise PermissionDenied("لغو مرسوله فقط برای مالک و مدیر فروشگاه مجاز است.")

        reason, error = _cancel_reason_from_post(request.POST)
        if error:
            messages.error(request, error)
            return redirect('orders:vendor_order_detail', vendor_order_id=vendor_order.id)
    if new_status in dict(VendorOrder.STATUS_CHOICES):
        ok, msg = vendor_order.change_status(new_status, by=request.user, reason=reason)
        if ok:
            messages.success(request, f'وضعیت مرسوله به «{vendor_order.get_status_display()}» تغییر کرد.')
        else:
            messages.error(request, msg)
    return redirect('orders:vendor_order_detail', vendor_order_id=vendor_order.id)
