from django.utils import timezone

from applications.models import Application
from properties.models import Property

from .models import Agreement


def expire_advance(agreement):
    """Release an elapsed reservation. The caller must hold the agreement lock."""
    if (agreement.status != Agreement.STATUS_PENDING_ADVANCE
            or agreement.advance_payment_status != Agreement.ADVANCE_STATUS_PENDING
            or not agreement.advance_payment_deadline or agreement.advance_payment_deadline > timezone.now()):
        return False
    if agreement.rent_payments.filter(paid_at__isnull=False).exists():
        return False
    agreement.status = Agreement.STATUS_TERMINATED
    agreement.advance_payment_status = Agreement.ADVANCE_STATUS_EXPIRED
    agreement.save(update_fields=['status', 'advance_payment_status', 'updated_at'])
    Application.objects.filter(pk=agreement.application_id, status=Application.STATUS_ACCEPTED).update(
        status=Application.STATUS_REJECTED, rejection_reason='Advance payment deadline expired.',
        updated_at=timezone.now(),
    )
    listing = Property.objects.select_for_update().get(pk=agreement.property_id)
    if listing.verification_status == 'verified' and not listing.agreements.filter(
        status__in=[Agreement.STATUS_ACTIVE, Agreement.STATUS_PENDING_ADVANCE],
    ).exists():
        listing.is_available = True
        listing.save(update_fields=['is_available', 'updated_at'])
    return True
