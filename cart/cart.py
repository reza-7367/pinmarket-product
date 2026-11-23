from decimal import Decimal

from django.db import transaction

from stores.models import Product

from .models import Cart as DBCart, CartItem

SESSION_KEY = 'cart'


def get_product_problem(product, quantity):
    """اگر محصول به هر دلیلی قابل خرید نباشد، پیام خطا برمی‌گرداند؛ وگرنه None."""
    store = product.store
    if not product.is_active:
        return f'محصول «{product.name}» دیگر فعال نیست.'
    if not store.is_active:
        return f'فروشگاه «{store.name}» در حال حاضر فعال نیست.'
    if not store.is_open:
        # کلید دستیِ فروشنده خاموش است؛ برای این حالت زمان بازگشایی مشخصی نداریم
        return f'فروشگاه «{store.name}» فعلاً سفارش نمی‌پذیرد.'
    if product.stock < quantity:
        if product.stock <= 0:
            return f'محصول «{product.name}» ناموجود است.'
        return f'موجودی «{product.name}» کافی نیست (حداکثر {product.stock} عدد).'
    return None


class Cart:
    """
    سبد خرید مبتنی بر سشن. فقط شناسه و تعداد در سشن ذخیره می‌شود؛
    قیمت همیشه در لحظه از دیتابیس خوانده می‌شود تا قیمت قدیمی استفاده نشود.
    برای کاربر لاگین‌شده، سبد در دیتابیس هم همگام می‌شود.
    """

    def __init__(self, request):
        self.request = request
        self.session = request.session
        self.cart = self.session.get(SESSION_KEY) or {}
        self._items = None

    # ---------- تغییرات ----------
    def add(self, product, quantity=1, override_quantity=False):
        pid = str(product.id)
        entry = self.cart.setdefault(pid, {'quantity': 0})
        if override_quantity:
            entry['quantity'] = quantity
        else:
            entry['quantity'] += quantity
        self.save()

    def remove(self, product):
        if self.cart.pop(str(product.id), None) is not None:
            self.save()

    def clear(self):
        self.cart = {}
        self.session.pop(SESSION_KEY, None)
        self.session.modified = True
        self._items = None
        self._persist()

    def save(self):
        self.session[SESSION_KEY] = self.cart
        self.session.modified = True
        self._items = None
        self._persist()

    def _persist(self):
        user = getattr(self.request, 'user', None)
        if not (user and user.is_authenticated):
            return
        ids = [int(pid) for pid in self.cart.keys()]
        existing = set(Product.objects.filter(id__in=ids).values_list('id', flat=True))
        with transaction.atomic():
            db_cart = DBCart.objects.filter(user=user).first() or DBCart.objects.create(user=user)
            db_cart.items.all().delete()
            CartItem.objects.bulk_create([
                CartItem(cart=db_cart, product_id=int(pid), quantity=data['quantity'])
                for pid, data in self.cart.items()
                if int(pid) in existing and data.get('quantity', 0) > 0
            ])

    # ---------- خواندن ----------
    def _load(self):
        if self._items is None:
            ids = [int(pid) for pid in self.cart.keys()]
            products = {
                p.id: p
                for p in Product.objects.filter(id__in=ids).select_related('store')
            }
            items = []
            for pid, data in self.cart.items():
                product = products.get(int(pid))
                if product is None:  # محصول حذف شده است
                    continue
                qty = int(data.get('quantity', 0))
                price = Decimal(product.price)
                items.append({
                    'product': product,
                    'price': price,
                    'quantity': qty,
                    'total_price': price * qty,
                    'problem': get_product_problem(product, qty),
                    # فروشگاه خارج از ساعت کاری است (مشتری می‌تواند «ارسال در اولین ساعت کاری» را انتخاب کند)
                    'closed_now': product.store.is_open and not product.store.is_within_hours(),
                })
            self._items = items
        return self._items

    def __iter__(self):
        return iter(self._load())

    def __len__(self):
        return sum(int(item.get('quantity', 0)) for item in self.cart.values())

    def get_total_price(self):
        return sum((item['total_price'] for item in self._load()), Decimal(0))

    def item_count(self):
        """تعداد اقلام (محصولات متفاوت) داخل سبد؛ برای شمارنده‌ی بالای صفحه."""
        return sum(1 for d in self.cart.values() if int(d.get('quantity', 0)) > 0)

    def get_problems(self):
        return [item['problem'] for item in self._load() if item['problem']]

    def get_closed_stores(self):
        """فروشگاه‌های خارج از ساعت کاری که در سبد کالا دارند (بدون تکرار)."""
        stores = {}
        for item in self._load():
            if item['closed_now'] and not item['problem']:
                stores[item['product'].store_id] = item['product'].store
        return list(stores.values())

    def get_notices(self):
        notices = []
        for store in self.get_closed_stores():
            notices.append(
                f'«{store.name}» الان بسته است (ساعت کاری: {store.hours_text}). '
                f'هنگام ثبت سفارش می‌توانید «ارسال در اولین ساعت کاری» را انتخاب کنید یا کالاهای این فروشگاه را از سفارش حذف کنید.'
            )
        return notices


def merge_carts_on_login(request, guest_cart):
    """سبد مهمان را با سبد ذخیره‌شده‌ی کاربر در دیتابیس ادغام می‌کند."""
    user = request.user
    merged = {}
    db_cart = DBCart.objects.filter(user=user).first()
    if db_cart:
        for item in db_cart.items.all():
            merged[str(item.product_id)] = {'quantity': item.quantity}
    for pid, data in (guest_cart or {}).items():
        qty = int(data.get('quantity', 0))
        if qty <= 0:
            continue
        if pid in merged:
            merged[pid]['quantity'] += qty
        else:
            merged[pid] = {'quantity': qty}
    cart = Cart(request)
    cart.cart = merged
    cart.save()
