from django import template

from common.jalali import format_jalali, format_money, to_persian_digits

register = template.Library()


@register.filter
def jdate(value):
    """۱۴۰۵/۰۸/۰۸"""
    return format_jalali(value)


@register.filter
def jdatetime(value):
    """۱۴۰۵/۰۸/۰۸ - ۱۴:۳۰"""
    return format_jalali(value, with_time=True)


@register.filter
def jdate_long(value):
    """۸ آبان ۱۴۰۵"""
    return format_jalali(value, long_month=True)


@register.filter
def fa_digits(value):
    return to_persian_digits(value)


@register.filter
def money(value):
    """۲۵٬۰۰۰ — قالب واحد نمایش مبلغ (ارقام فارسی + جداکننده‌ی هزارگان)."""
    try:
        return format_money(value)
    except (TypeError, ValueError):
        return value
