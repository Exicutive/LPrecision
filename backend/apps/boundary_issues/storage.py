from django.conf import settings
from django.core.files.storage import FileSystemStorage


class PrivateBoundaryIssueStorage(FileSystemStorage):
    """Evidence is available only through authenticated download endpoints."""

    def __init__(self):
        super().__init__(location=settings.PRIVATE_MEDIA_ROOT, base_url=None)

