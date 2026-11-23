from .cart import Cart


def cart(request):
    c = Cart(request)
    return {'cart': c, 'cart_items_count': c.item_count()}
