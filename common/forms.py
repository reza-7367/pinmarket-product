from django import forms

from .textrules import check_text, RULES  # noqa: F401  (RULES برای استفاده‌ی فرم‌ها)


class RuleFormMixin:
    """
    محدودیت طول و نوع کاراکتر (فارسی/انگلیسی) را هم سمت سرور اعمال می‌کند
    و هم با ویژگی‌های data-script و maxlength به مرورگر (و اسکریپت هشدار) می‌دهد.

    rules:        {'نام_فیلد': ('fa'|'fa_text'|'mixed'|'slug'|'password', min, max)}
    digit_fields: {'نام_فیلد': تعداد_ارقام_حداکثر}
    """

    rules = {}
    digit_fields = {}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, (kind, mn, mx) in self.rules.items():
            field = self.fields.get(name)
            if field is None:
                continue
            attrs = field.widget.attrs
            attrs['data-script'] = kind
            if mx:
                attrs['maxlength'] = mx
            if kind in ('slug', 'password'):
                attrs['dir'] = 'ltr'
            if kind == 'password':
                attrs['autocomplete'] = 'new-password'
        for name, mx in self.digit_fields.items():
            field = self.fields.get(name)
            if field is None:
                continue
            field.widget.attrs.update({
                'data-script': 'digits', 'maxlength': mx, 'dir': 'ltr', 'inputmode': 'numeric',
            })

    def clean(self):
        cleaned = super().clean()
        for name, (kind, mn, mx) in self.rules.items():
            if name not in cleaned or name in self.errors:
                continue
            value = cleaned.get(name)
            if value in (None, ''):
                continue
            new_value, error = check_text(value, kind, mn, mx)
            if error:
                self.add_error(name, error)
            else:
                cleaned[name] = new_value
        return cleaned
