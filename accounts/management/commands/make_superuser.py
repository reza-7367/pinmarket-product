from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = 'کاربر موجود را فعال، کارمند و ابرکاربر می‌کند (برای بازیابی دسترسی ادمین).'

    def add_arguments(self, parser):
        parser.add_argument('mobile', help='شماره موبایل کاربر (مثلاً 09123456789 یا +989123456789)')

    def handle(self, *args, **options):
        User = get_user_model()
        try:
            user = User.objects.get_by_natural_key(options['mobile'])
        except User.DoesNotExist:
            raise CommandError(f"کاربری با شماره «{options['mobile']}» پیدا نشد.")
        user.is_active = True
        user.is_staff = True
        user.is_superuser = True
        user.save(update_fields=['is_active', 'is_staff', 'is_superuser'])
        self.stdout.write(self.style.SUCCESS(f'«{user.mobile}» اکنون فعال، کارمند و ابرکاربر است.'))
