"""eSewa ePay v2 form submission and transaction status confirmation."""
import base64
import binascii
import hashlib
import hmac
import json
import re
from datetime import timedelta
from decimal import Decimal
from http.client import HTTPException
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.utils import timezone
from rest_framework.exceptions import APIException, ValidationError

from .models import EsewaPaymentLog


FORM_FIELDS = 'total_amount,transaction_uuid,product_code'
CALLBACK_FIELDS = 'transaction_code,status,total_amount,transaction_uuid,product_code,signed_field_names'


class PaymentUnavailable(APIException):
    status_code = 503
    default_detail = 'Online payments are not configured. No payment was made.'


def gateway_enabled():
    if not all(value.strip() for value in (
        settings.ESEWA_SECRET_KEY, settings.ESEWA_MERCHANT_ID,
        settings.ESEWA_PAYMENT_URL, settings.ESEWA_VERIFY_URL,
    )):
        return False
    if settings.DEBUG:
        return True
    return (
        settings.ESEWA_MERCHANT_ID.upper() != 'EPAYTEST'
        and settings.ESEWA_PAYMENT_URL.startswith('https://epay.esewa.com.np/')
        and settings.ESEWA_VERIFY_URL.startswith('https://esewa.com.np/')
        and settings.FRONTEND_URL.startswith('https://')
    )


def require_gateway():
    if not gateway_enabled():
        raise PaymentUnavailable()


def generate_esewa_signature(secret_key, message):
    digest = hmac.new(secret_key.encode(), message.encode(), hashlib.sha256).digest()
    return base64.b64encode(digest).decode('ascii')


def _message(fields, values):
    return ','.join(f'{key}={values[key]}' for key in fields.split(','))


def create_checkout(payment, *, advance=False):
    """Called with the agreement and payment locked by the caller."""
    require_gateway()
    if payment.paid_at or payment.esewa_verified or payment.esewa_logs.filter(
        status__in=[EsewaPaymentLog.STATUS_COMPLETE, EsewaPaymentLog.STATUS_REVIEW],
    ).exists():
        raise ValidationError({'detail': 'This payment has already been received or is under review.'})
    total = payment.amount + payment.late_fee
    if total <= 0:
        raise ValidationError({'detail': 'The payment total must be positive.'})
    # A double click or two parallel requests should submit the same transaction.
    log = payment.esewa_logs.filter(
        status=EsewaPaymentLog.STATUS_PENDING, expected_total=total, is_advance=advance,
        created_at__gte=timezone.now() - timedelta(minutes=1),
    ).first()
    if not log:
        log = EsewaPaymentLog.objects.create(payment=payment, expected_total=total, is_advance=advance)
    form = {
        'amount': str(payment.amount),
        'tax_amount': '0',
        'product_service_charge': str(payment.late_fee),
        'product_delivery_charge': '0',
        'total_amount': str(total),
        'transaction_uuid': log.transaction_uuid,
        'product_code': settings.ESEWA_MERCHANT_ID,
        'success_url': f'{settings.FRONTEND_URL}/payment/esewa/verify/',
        'failure_url': f'{settings.FRONTEND_URL}/payment/esewa/failure/',
        'signed_field_names': FORM_FIELDS,
    }
    form['signature'] = generate_esewa_signature(settings.ESEWA_SECRET_KEY, _message(FORM_FIELDS, form))
    return {
        'payment_url': settings.ESEWA_PAYMENT_URL,
        'payment_id': str(payment.id),
        'agreement_id': str(payment.agreement_id),
        'form_data': form,
    }


def _amount(value):
    # ePay may format the callback amount with thousands separators.
    text = str(value)
    if len(text) > 32:
        return None
    if not re.fullmatch(r'(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]{1,2})?', text):
        return None
    return Decimal(text.replace(',', ''))


def verify_esewa_signature(secret_key, data_dict):
    if not secret_key or not isinstance(data_dict, dict) or data_dict.get('signed_field_names') != CALLBACK_FIELDS:
        return False
    if not all(isinstance(data_dict.get(key), str) and data_dict[key]
               for key in CALLBACK_FIELDS.split(',') if key != 'total_amount'):
        return False
    signature = data_dict.get('signature')
    if not isinstance(signature, str) or not signature.isascii() or _amount(data_dict.get('total_amount')) is None:
        return False
    try:
        expected = generate_esewa_signature(secret_key, _message(CALLBACK_FIELDS, data_dict))
    except UnicodeEncodeError:
        return False
    return hmac.compare_digest(expected, signature)


def decode_callback(encoded):
    require_gateway()
    try:
        data = encoded.replace(' ', '+')
        decoded = base64.b64decode(data + '=' * (-len(data) % 4), validate=True)
        callback = json.loads(decoded)
    except (ValueError, binascii.Error, RecursionError) as exc:
        raise ValidationError({'detail': 'Invalid payment data.'}) from exc

    if not verify_esewa_signature(settings.ESEWA_SECRET_KEY, callback):
        raise ValidationError({'detail': 'Invalid payment signature.'})
    if (callback['product_code'] != settings.ESEWA_MERCHANT_ID or
            callback['status'] != 'COMPLETE' or len(callback['transaction_code']) > 100 or
            len(callback['transaction_uuid']) > 100):
        raise ValidationError({'detail': 'The transaction is incomplete or belongs to a different merchant.'})
    return callback


def confirm_transaction(log, callback):
    """Confirm with the provider before taking any database locks or issuing a receipt."""
    if log.expected_total is None or _amount(callback['total_amount']) != log.expected_total:
        raise ValidationError({'detail': 'The returned amount does not match this checkout.'})
    query = urlencode({
        'product_code': settings.ESEWA_MERCHANT_ID,
        'transaction_uuid': log.transaction_uuid,
        'total_amount': str(log.expected_total),
    })
    request = Request(f'{settings.ESEWA_VERIFY_URL}?{query}', headers={'Accept': 'application/json'})
    try:
        with urlopen(request, timeout=10) as response:
            result = json.loads(response.read(16384))
    except (OSError, HTTPException, ValueError, RecursionError) as exc:
        raise PaymentUnavailable('Could not confirm with eSewa. Retry verification before paying again.') from exc

    if not isinstance(result, dict) or result.get('status') in (None, 'PENDING', 'AMBIGUOUS'):
        raise PaymentUnavailable('Awaiting confirmation from eSewa. Retry verification before paying again.')
    if (result.get('status') != 'COMPLETE' or
            result.get('transaction_uuid') != log.transaction_uuid or
            result.get('product_code') != settings.ESEWA_MERCHANT_ID or
            _amount(result.get('total_amount')) != log.expected_total or
            result.get('ref_id') != callback['transaction_code']):
        raise ValidationError({'detail': 'eSewa did not confirm the matching payment. Please check your transaction history.'})
    return result
