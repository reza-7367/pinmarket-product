"""
قوانین اعتبارسنجی متن (بدون وابستگی به Django تا جداگانه قابل تست باشد).

انواع (kind):
  fa        فقط حروف فارسی و فاصله           (نام، نام خانوادگی، استان، شهر)
  fa_text   فارسی + ارقام + علائم نگارشی      (آدرس، محله) — حروف لاتین مجاز نیست
  mixed     فارسی یا انگلیسی + ارقام + علائم  (نام فروشگاه/محصول، عنوان، توضیحات)
  slug      فقط a-z و ۰-۹ و خط تیره           (شناسه فروشگاه در آدرس سایت)
  password  فقط کاراکترهای قابل‌چاپ ASCII (کیبورد انگلیسی)
برای تغییر محدودیت‌ها، همین جدول RULES را ویرایش کنید.
"""
import re

FA_LETTERS = 'ءآأؤإئابةتثجحخدذرزسشصضطظعغفقكلمنهوىيپچژکگی\u200c'
DIGITS = '0123456789۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩'
PUNCT = ".,،؛:!؟?()-_/#@&%+*'\"«»"

# (kind, min_len, max_len)
RULES = {
    'person_name': ('fa', 2, 30),
    'full_name': ('fa', 3, 60),
    'place_name': ('fa', 2, 30),
    'neighborhood': ('fa_text', 2, 40),
    'address': ('fa_text', 10, 300),
    'title': ('mixed', 2, 30),
    'store_name': ('mixed', 3, 60),
    'product_name': ('mixed', 2, 80),
    'description': ('mixed', 0, 1000),
    'slug': ('slug', 3, 50),
    'password': ('password', 8, 64),
}

KIND_MESSAGES = {
    'fa': 'فقط حروف فارسی مجاز است؛ لطفاً کیبورد را روی فارسی بگذارید.',
    'fa_text': 'این کادر را فارسی پر کنید (حروف انگلیسی مجاز نیست؛ ارقام و علائم نگارشی مجاز است).',
    'mixed': 'فقط حروف فارسی یا انگلیسی، ارقام و علائم نگارشی معمول مجاز است.',
    'slug': 'فقط حروف کوچک انگلیسی، ارقام و خط تیره مجاز است (مثال: bahar-market).',
    'password': 'رمز عبور باید فقط با کیبورد انگلیسی (حروف، ارقام و نمادهای لاتین، بدون فاصله) نوشته شود.',
}


def normalize_persian(text):
    """ي/ك عربی را به ی/ک فارسی تبدیل می‌کند و فاصله‌های اضافه را جمع می‌کند."""
    text = text.replace('ي', 'ی').replace('ك', 'ک').replace('ى', 'ی')
    text = re.sub(r'[ \t]+', ' ', text)
    return text.strip()


def _allowed(kind):
    if kind == 'fa':
        return set(FA_LETTERS) | {' '}
    if kind == 'fa_text':
        return set(FA_LETTERS) | set(DIGITS) | set(PUNCT) | {' ', '\n', '\r'}
    if kind == 'mixed':
        latin = set('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ')
        return set(FA_LETTERS) | latin | set(DIGITS) | set(PUNCT) | {' ', '\n', '\r'}
    return None


def check_text(value, kind, min_len=0, max_len=0):
    """(مقدار تمیزشده، پیام خطا یا None) را برمی‌گرداند."""
    if value is None:
        return value, None
    if kind == 'password':
        if len(value) < min_len:
            return value, f'رمز عبور باید حداقل {min_len} نویسه باشد.'
        if max_len and len(value) > max_len:
            return value, f'رمز عبور نباید بیشتر از {max_len} نویسه باشد.'
        if not all(0x21 <= ord(c) <= 0x7E for c in value):
            return value, KIND_MESSAGES['password']
        return value, None

    value = normalize_persian(value) if kind != 'slug' else value.strip().lower()
    if value == '':
        return value, None
    if min_len and len(value) < min_len:
        return value, f'حداقل {min_len} نویسه وارد کنید.'
    if max_len and len(value) > max_len:
        return value, f'حداکثر {max_len} نویسه مجاز است (الان {len(value)} نویسه).'

    if kind == 'slug':
        if not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', value):
            return value, KIND_MESSAGES['slug']
        return value, None

    allowed = _allowed(kind)
    bad = [c for c in value if c not in allowed]
    if bad:
        shown = ''.join(dict.fromkeys(bad))[:5]
        return value, f'کاراکتر غیرمجاز «{shown}». ' + KIND_MESSAGES[kind]
    if kind in ('fa', 'fa_text'):
        if sum(1 for c in value if c in FA_LETTERS) < 2:
            return value, 'متن باید شامل حروف فارسی باشد.'
    elif kind == 'mixed':
        letters = set(FA_LETTERS) | set('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ')
        if sum(1 for c in value if c in letters) < 2:
            return value, 'متن باید شامل حداقل دو حرف باشد.'
    return value, None


if __name__ == '__main__':
    ok = lambda v, *r: check_text(v, *r)[1] is None
    assert ok('علی', 'fa', 2, 30)
    assert ok('رضا محمدی', 'fa', 2, 30)
    assert not ok('Ali', 'fa', 2, 30)               # انگلیسی در کادر فارسی
    assert not ok('علی۱', 'fa', 2, 30)              # رقم در نام
    assert not ok('ع', 'fa', 2, 30)                 # خیلی کوتاه
    assert check_text('علي كريمي', 'fa', 2, 30)[0] == 'علی کریمی'   # نرمال‌سازی ي/ك
    assert ok('تهران، خیابان ولیعصر، پلاک ۱۲، واحد 3', 'fa_text', 10, 300)
    assert not ok('Tehran Valiasr Street 12', 'fa_text', 10, 300)
    assert not ok('تهران ' * 60, 'fa_text', 10, 300)  # طولانی
    assert ok('Coca-Cola ۱.۵ لیتری', 'mixed', 2, 80)
    assert not ok('نوشابه <script>', 'mixed', 2, 80)
    assert not ok('نوشابه 😀', 'mixed', 2, 80)
    assert ok('bahar-market', 'slug', 3, 50)
    assert not ok('بهار', 'slug', 3, 50)
    assert not ok('bahar market', 'slug', 3, 50)
    assert ok('Pass123!word', 'password', 8, 64)
    assert not ok('رمز12345678', 'password', 8, 64)  # فارسی در رمز
    assert not ok('short1!', 'password', 8, 64)
    assert not ok('has space 123', 'password', 8, 64)
    print('textrules OK')
