from django.conf import settings
from django.test.runner import DiscoverRunner


class BackendTestRunner(DiscoverRunner):
    """Discover the Django apps even when manage.py runs from the monorepo root."""

    def build_suite(self, test_labels=None, *args, **kwargs):
        return super().build_suite(test_labels or [str(settings.BASE_DIR)], *args, **kwargs)
