"""Settle a confirmed checkout once, without holding database locks during I/O."""
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import APIException

from agreements.models import Agreement
from utilities.models import UtilityBill

from .esewa import confirm_transaction, decode_callback
from .models import EsewaPaymentLog, RentPayment


class ReviewRequired(APIException):
    status_code = 409
    default_detail = 'This transaction needs review. Keep your eSewa reference and contact support before paying again.'


def payment_is_current(agreement, payment, bill, *, advance):
    if payment.paid_at or payment.esewa_verified or payment.amount <= 0:
        return False
    month = payment.payment_month
    if advance:
        return (
            agreement.status == Agreement.STATUS_PENDING_ADVANCE
            and agreement.advance_payment_status == Agreement.ADVANCE_STATUS_PENDING
            and (not agreement.advance_payment_deadline or timezone.now() < agreement.advance_payment_deadline)
            and month == agreement.start_date.replace(day=1)
            and payment.amount == (agreement.advance_amount or agreement.rent_amount)
            and not payment.late_fee and not payment.bill_id
        )
    if (agreement.status != Agreement.STATUS_ACTIVE
            or not agreement.start_date.replace(day=1) <= month <= agreement.end_date.replace(day=1)):
        return False
    if not payment.bill_id:
        return payment.amount == agreement.rent_amount and not agreement.utility_bills.filter(
            billing_month__year=month.year, billing_month__month=month.month,
        ).exists()
    return (
        bill is not None and bill.pk == payment.bill_id and bill.agreement_id == agreement.pk
        and bill.status in (UtilityBill.STATUS_UNPAID, UtilityBill.STATUS_OVERDUE)
        and bill.billing_month.replace(day=1) == month and bill.total_amount == payment.amount
    )


def receipt(log, payment):
    return {
        'detail': 'Payment verified successfully.',
        'payment_id': str(payment.pk),
        'receipt_no': payment.receipt_no,
        'amount': str(log.expected_total),
        'transaction_code': log.transaction_code,
        'payment_month': payment.payment_month.isoformat(),
        'agreement_activated': log.is_advance,
    }


def verify_checkout(encoded, tenant):
    callback = decode_callback(encoded)
    attempt = get_object_or_404(
        EsewaPaymentLog.objects.select_related('payment'),
        transaction_uuid=callback['transaction_uuid'], payment__agreement__tenant=tenant,
    )
    if attempt.status == EsewaPaymentLog.STATUS_REVIEW or attempt.expected_total is None:
        raise ReviewRequired()
    if attempt.status == EsewaPaymentLog.STATUS_COMPLETE:
        if (attempt.transaction_code != callback['transaction_code'] or not attempt.payment.paid_at
                or not attempt.payment.esewa_verified):
            raise ReviewRequired()
        return receipt(attempt, attempt.payment)

    confirmation = confirm_transaction(attempt, callback)
    # Lock each table separately. PostgreSQL disallows FOR UPDATE on the
    # nullable side of a join. All payment writers lock the agreement first.
    with transaction.atomic():
        agreement = get_object_or_404(Agreement.objects.select_for_update(),
                                      pk=attempt.payment.agreement_id, tenant=tenant)
        bill = None
        if attempt.payment.bill_id:
            bill = UtilityBill.objects.select_for_update().filter(pk=attempt.payment.bill_id).first()
        payment = get_object_or_404(RentPayment.objects.select_for_update(), pk=attempt.payment_id, agreement=agreement)
        log = get_object_or_404(EsewaPaymentLog.objects.select_for_update(), pk=attempt.pk, payment=payment)
        if log.status == EsewaPaymentLog.STATUS_COMPLETE:
            if log.transaction_code != callback['transaction_code']:
                raise ReviewRequired()
            return receipt(log, payment)
        if log.status == EsewaPaymentLog.STATUS_REVIEW:
            raise ReviewRequired()

        log.transaction_code = callback['transaction_code']
        log.raw_response = {'callback': callback, 'confirmation': confirmation}
        if (log.expected_total != attempt.expected_total or log.expected_total != payment.amount + payment.late_fee
                or not payment_is_current(agreement, payment, bill, advance=log.is_advance)
                or payment.esewa_logs.filter(status__in=['COMPLETE', 'REVIEW']).exists()):
            # The provider has confirmed money moved, but the balance or
            # agreement changed. Persist the evidence without issuing a receipt.
            log.status = EsewaPaymentLog.STATUS_REVIEW
        else:
            log.status = EsewaPaymentLog.STATUS_COMPLETE
            payment.paid_at = timezone.now()
            payment.esewa_verified = True
            payment.save(update_fields=['paid_at', 'esewa_verified', 'receipt_no'])
            if bill:
                bill.status = UtilityBill.STATUS_PAID
                bill.save(update_fields=['status', 'updated_at'])
            if log.is_advance:
                agreement.advance_payment_status = Agreement.ADVANCE_STATUS_PAID
                agreement.status = Agreement.STATUS_ACTIVE
                agreement.save(update_fields=['advance_payment_status', 'status', 'updated_at'])
        log.save(update_fields=['status', 'transaction_code', 'raw_response', 'updated_at'])

    if log.status == EsewaPaymentLog.STATUS_REVIEW:
        raise ReviewRequired()
    return receipt(log, payment)
