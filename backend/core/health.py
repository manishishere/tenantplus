import logging

from django.db import DatabaseError
from django.http import JsonResponse
from django.views.decorators.http import require_safe

from properties.models import Property

logger = logging.getLogger(__name__)


@require_safe
def readiness(request):
    """Check the listing and account tables, including on an empty database."""
    try:
        Property.objects.filter(landlord__is_active=True, verification_status='verified').exists()
    except DatabaseError:
        logger.exception('TenantPlus database readiness check failed')
        return JsonResponse({'status': 'unavailable'}, status=503)
    return JsonResponse({'status': 'ok'})
