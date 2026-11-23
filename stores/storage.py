from django.conf import settings
from django.core.files.storage import FileSystemStorage


class PrivatePendingLogoStorage(FileSystemStorage):
    """Private storage for unapproved logos; public URL access is disabled."""

    def url(self, name):
        raise ValueError("Private pending logos have no public URL.")


def get_private_pending_logo_storage():
    return PrivatePendingLogoStorage(
        location=settings.PRIVATE_MEDIA_ROOT,
        base_url=None,
    )
