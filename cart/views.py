from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from stores.models import Product

from .cart import Cart, get_product_problem


def _back(request, default='stores:store_list'):
    ref = request.META.get('HTTP_REFERER')
    if ref and url_has_allowed_host_and_scheme(
        ref, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return redirect(ref)
    return redirect(default)


def _is_ajax(request):
    return request.headers.get('x-requested-with') == 'XMLHttpRequest'


@require_POST
def cart_add(request, product_id):
    cart = Cart(request)
    product = get_object_or_404(Product.objects.select_related('store'), id=product_id)

    try:
        quantity = int(request.POST.get('quantity', 1))
    except (TypeError, ValueError):
        quantity = 1
    quantity = max(1, min(quantity, 999))

    current = cart.cart.get(str(product.id), {}).get('quantity', 0)
    problem = get_product_problem(product, current + quantity)
    if problem:
        if _is_ajax(request):
            return JsonResponse({'success': False, 'error': problem})
        messages.error(request, problem)
        return _back(request)

    cart.add(product=product, quantity=quantity)

    if _is_ajax(request):
        return JsonResponse({
            'success': True,
            'product_name': product.name,
            'cart_total': len(cart),            # جمع تعداد واحدها
            'cart_count': cart.item_count(),    # تعداد اقلام (برای شمارنده‌ی بالای صفحه)
        })
    return _back(request)


def cart_count(request):
    return JsonResponse({'count': Cart(request).item_count()})


@require_POST
def cart_remove(request, product_id):
    cart = Cart(request)
    product = get_object_or_404(Product, id=product_id)
    cart.remove(product)
    return redirect('cart:cart_detail')


def cart_detail(request):
    cart = Cart(request)
    return render(request, 'cart/cart_detail.html', {
        'cart': cart,
        'cart_problems': cart.get_problems(),
        'cart_notices': cart.get_notices(),
    })


@require_POST
def cart_update(request, product_id):
    cart = Cart(request)
    product = get_object_or_404(Product, id=product_id)

    try:
        quantity = int(request.POST.get('quantity', 1))
    except (TypeError, ValueError):
        quantity = 1

    if quantity > 0 and product.stock > 0:
        if quantity > product.stock:
            messages.error(request, f'موجودی انبار کافی نیست. حداکثر مقدار قابل سفارش {product.stock} عدد است.')
            quantity = product.stock
        cart.add(product=product, quantity=quantity, override_quantity=True)
    else:
        cart.remove(product)

    return redirect('cart:cart_detail')
