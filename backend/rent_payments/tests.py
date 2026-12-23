import base64
import json
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import User
from agreements.models import Agreement
from applications.models import Application
from properties.models import Property
from utilities.models import UtilityBill

from .esewa import CALLBACK_FIELDS, generate_esewa_signature
from .models import EsewaPaymentLog, RentPayment


@override_settings(
    DEBUG=False, FRONTEND_URL='https://app.example.test', ESEWA_SECRET_KEY='test-only',
    ESEWA_MERCHANT_ID='TEST-MERCHANT', ESEWA_PAYMENT_URL='https://epay.esewa.com.np/api/epay/main/v2/form',
    ESEWA_VERIFY_URL='https://esewa.com.np/api/epay/transaction/status/',
)
class CheckoutTests(APITestCase):
    verify_url = '/api/rent-payments/esewa/verify/'
    initiate_url = '/api/rent-payments/esewa/initiate/'

    def setUp(self):
        self.tenant = User.objects.create_user('tenant@example.test', is_verified=True, is_email_verified=True)
        self.landlord = User.objects.create_user('owner@example.test', role='landlord', is_verified=True, is_email_verified=True)
        self.prop = Property.objects.create(title='Test home', landlord=self.landlord, rent_amount=10000,
                                            verification_status='verified', is_available=False)
        self.app = Application.objects.create(property=self.prop, tenant=self.tenant, status='accepted')
        self.month = timezone.localdate().replace(day=1)
        self.lease = Agreement.objects.create(
            property=self.prop, tenant=self.tenant, landlord=self.landlord, application=self.app,
            rent_amount=10000, start_date=self.month, end_date=self.month + timedelta(days=364),
        )
        self.advance_url = f'/api/agreements/{self.lease.pk}/pay-advance/'
        self.client.force_authenticate(self.tenant)
        self.gateway = self.enter_patch()

    def enter_patch(self):
        gateway = patch('rent_payments.esewa.urlopen')
        self.addCleanup(gateway.stop)
        return gateway.start()

    def advance(self):
        self.lease.status = 'pending_advance'
        self.lease.advance_amount = Decimal('10000.00')
        self.lease.advance_payment_deadline = timezone.now() + timedelta(hours=24)
        self.lease.save()
        return self.client.post(self.advance_url)

    def bill(self, month=None, total=11200):
        return UtilityBill.objects.create(
            agreement=self.lease, billing_month=month or self.month, total_amount=total,
            due_date=self.month + timedelta(days=10),
        )

    def create(self, **kwargs):
        data = {'agreement': self.lease.pk, 'payment_month': self.month, **kwargs}
        return self.client.post('/api/rent-payments/', data, format='json')

    def initiate(self, payment):
        return self.client.post(self.initiate_url, {'payment': payment.pk})

    def callback(self, log, **changes):
        data = {
            'transaction_code': 'REF-123', 'transaction_uuid': log.transaction_uuid,
            'product_code': 'TEST-MERCHANT', 'total_amount': f'{log.expected_total:,.2f}',
            'status': 'COMPLETE', 'signed_field_names': CALLBACK_FIELDS, **changes,
        }
        message = ','.join(f'{key}={data[key]}' for key in CALLBACK_FIELDS.split(','))
        data['signature'] = generate_esewa_signature('test-only', message)
        return {'data': base64.b64encode(json.dumps(data).encode()).decode()}

    def provider(self, log, **overrides):
        result = {
            'status': 'COMPLETE', 'product_code': 'TEST-MERCHANT',
            'transaction_uuid': log.transaction_uuid, 'total_amount': float(log.expected_total),
            'ref_id': 'REF-123', **overrides,
        }
        self.gateway.return_value.__enter__.return_value.read.return_value = json.dumps(result).encode()

    def test_statement_controls_month_and_amount(self):
        bill = self.bill()
        self.assertEqual(self.create(amount='0.01').status_code, 400)
        self.assertEqual(self.create(bill=bill.pk, payment_month=self.month + timedelta(days=35)).status_code, 400)
        self.assertFalse(RentPayment.objects.exists())
        result = self.create(amount='11200.00', bill=bill.pk)
        self.assertEqual(result.status_code, 201, result.data)
        payment = RentPayment.objects.get()
        self.assertEqual(payment.bill, bill)
        self.assertEqual(self.create(amount='10000.00').status_code, 400)
        self.assertEqual(self.create().data['id'], str(payment.pk))
        payment.refresh_from_db()
        self.assertEqual(payment.amount, 11200)

    def test_confirm_only_the_linked_statement_once(self):
        bill = self.bill()
        other = self.bill(self.month + timedelta(days=40))
        self.create(bill=bill.pk)
        payment = RentPayment.objects.get()
        payment.late_fee = Decimal('500')
        payment.save()
        result = self.initiate(payment)
        self.assertEqual(result.status_code, 200, result.data)
        form = result.data['form_data']
        self.assertEqual(form['product_service_charge'], '500.00')
        self.assertEqual(form['total_amount'], '11700.00')
        self.assertEqual(self.initiate(payment).data, result.data)
        log = EsewaPaymentLog.objects.get()
        self.provider(log)
        data = self.callback(log)
        result = self.client.post(self.verify_url, data)
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data['amount'], '11700.00')
        self.assertTrue(result.data['receipt_no'])
        payment.refresh_from_db()
        paid_at = payment.paid_at
        self.assertTrue(payment.esewa_verified)
        bill.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual((bill.status, other.status), ('paid', 'unpaid'))
        self.assertEqual(self.client.post(self.verify_url, data).data, result.data)
        self.gateway.assert_called_once()
        payment.refresh_from_db()
        self.assertEqual(payment.paid_at, paid_at)
        self.assertEqual(self.initiate(payment).status_code, 400)
        self.client.force_authenticate(self.landlord)
        self.assertEqual(self.client.post(f'/api/rent-payments/{payment.pk}/apply-late-fee/').status_code, 400)

    def test_only_server_confirmation_activates_advance(self):
        result = self.advance()
        self.assertEqual(result.status_code, 200, result.data)
        log = EsewaPaymentLog.objects.get()
        self.assertTrue(log.is_advance)
        self.assertEqual(log.expected_total, 10000)
        self.assertEqual(self.initiate(log.payment).status_code, 400)
        self.provider(log, status='PENDING')
        self.assertEqual(self.client.post(self.verify_url, self.callback(log)).status_code, 503)
        self.provider(log, ref_id='OTHER')
        self.assertEqual(self.client.post(self.verify_url, self.callback(log)).status_code, 400)
        self.lease.refresh_from_db()
        self.assertEqual(self.lease.status, 'pending_advance')
        self.assertIsNone(RentPayment.objects.get().paid_at)
        self.provider(log)
        self.assertTrue(self.client.post(self.verify_url, self.callback(log)).data['agreement_activated'])
        self.lease.refresh_from_db()
        self.assertEqual((self.lease.status, self.lease.advance_payment_status), ('active', 'paid'))
        self.assertEqual(self.client.post(self.advance_url).status_code, 400)

    def test_bad_or_unrelated_callbacks_do_not_change_ledger(self):
        self.advance()
        log = EsewaPaymentLog.objects.get()
        for data in [{'data': '!!!!!'}, {'data': 'W10='}, self.callback(log, status='PENDING'),
                     self.callback(log, product_code='OTHER'), self.callback(log, total_amount='1.00')]:
            self.assertEqual(self.client.post(self.verify_url, data).status_code, 400)
        self.assertEqual(self.client.get(self.verify_url, self.callback(log)).status_code, 405)
        self.client.force_authenticate(User.objects.create_user('other@example.test'))
        self.assertEqual(self.client.post(self.verify_url, self.callback(log)).status_code, 404)
        self.assertEqual(self.initiate(log.payment).status_code, 404)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.post(self.verify_url, self.callback(log)).status_code, 401)
        self.gateway.assert_not_called()
        log.refresh_from_db()
        self.assertEqual(log.status, 'PENDING')
        self.assertIsNone(log.payment.paid_at)

    def test_late_confirmation_is_preserved_for_manual_review(self):
        self.advance()
        log = EsewaPaymentLog.objects.get()
        self.provider(log)
        self.lease.advance_payment_deadline = timezone.now() - timedelta(minutes=1)
        self.lease.save()
        self.assertEqual(self.client.post(self.advance_url).status_code, 400)
        self.assertEqual(self.client.post(self.verify_url, self.callback(log)).status_code, 409)
        self.lease.refresh_from_db()
        log.refresh_from_db()
        self.prop.refresh_from_db()
        self.assertTrue(self.prop.is_available)
        self.assertEqual(self.lease.status, 'terminated')
        self.assertEqual(log.status, 'REVIEW')
        self.assertIsNone(log.payment.paid_at)
        self.assertEqual(self.client.get('/api/rent-payments/history/').status_code, 403)
        self.client.force_authenticate(User.objects.create_superuser('admin@example.test'))
        history = self.client.get('/api/rent-payments/history/').data['results']
        self.assertEqual(history[0]['status'], 'review')
        self.assertNotIn('raw_response', history[0])

    @override_settings(ESEWA_SECRET_KEY='')
    def test_missing_gateway_does_not_initiate_checkout(self):
        self.assertFalse(self.client.get('/api/accounts/profile/').data['checkout_enabled'])
        self.assertEqual(self.advance().status_code, 503)
        self.assertFalse(RentPayment.objects.exists())
        self.assertFalse(EsewaPaymentLog.objects.exists())

    @override_settings(ESEWA_MERCHANT_ID='EPAYTEST')
    def test_sandbox_merchant_is_disabled_in_production(self):
        self.assertEqual(self.advance().status_code, 503)
