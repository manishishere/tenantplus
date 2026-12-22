from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from rest_framework.test import APITestCase

from accounts.models import User
from agreements.models import Agreement
from applications.models import Application
from chat.models import Conversation
from properties.models import Property
from rent_payments.models import RentPayment
from utilities.models import UtilityBill


class DemoWorkflowTests(APITestCase):
    def setUp(self):
        with override_settings(DEBUG=True):
            call_command('seed_demo', stdout=StringIO())
        self.tenant = User.objects.get(email='tenant@example.test')
        self.owner = User.objects.get(email='landlord@example.test')
        self.lease = Agreement.objects.get()
        self.listing = Property.objects.get(tole='Baneshwor')
        self.client.force_authenticate(self.tenant)

    @override_settings(DEBUG=True)
    def test_second_run_preserves_edits_and_counts(self):
        self.tenant.full_name = 'Changed'
        self.tenant.save()
        call_command('seed_demo', stdout=StringIO())
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.full_name, 'Changed')
        self.assertEqual((User.objects.count(), Property.objects.count(), RentPayment.objects.count()), (2, 5, 2))

    @override_settings(DEBUG=False)
    def test_disabled_outside_debug(self):
        with self.assertRaises(CommandError):
            call_command('seed_demo', stdout=StringIO())

    def test_saved_list_toggle_and_search(self):
        saved = self.client.get('/api/properties/saved/')
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.data[0]['property']['id'], str(self.listing.id))
        response = self.client.post(f'/api/properties/{self.listing.id}/save/')
        self.assertFalse(response.data['saved'])
        self.assertEqual(self.client.get('/api/properties/saved/').data, [])
        self.assertTrue(self.client.post(f'/api/properties/{self.listing.id}/save/').data['saved'])
        response = self.client.get('/api/properties/?search=baneshwor&max_rent=12000')
        self.assertEqual(response.data['count'], 1)

    def test_apply_accept_and_prevent_double_booking(self):
        url = '/api/applications/'
        payload = {'property': self.listing.id, 'offered_rent_amount': '11000.00'}
        self.assertEqual(self.client.post(url, dict(payload, offered_rent_amount=-1)).status_code, 400)
        result = self.client.post(url, payload)
        self.assertEqual(result.status_code, 201)
        self.assertEqual(self.client.post(url, payload).status_code, 400)
        other = User.objects.create_user('other@example.test', is_verified=True, is_email_verified=True)
        self.client.force_authenticate(other)
        second = self.client.post(url, payload)
        self.client.force_authenticate(self.owner)
        for app, expected in ((result, 200), (second, 409)):
            response = self.client.patch(f"{url}{app.data['id']}/status/", {'status': 'accepted'})
            self.assertEqual(response.status_code, expected)
        lease = self.listing.agreements.get()
        self.assertEqual(lease.rent_amount, 11000)
        self.assertEqual(lease.status, 'pending_advance')
        self.assertEqual(self.client.patch(f'/api/properties/{self.listing.id}/toggle-availability/').status_code, 400)
        self.assertEqual(self.client.delete(f'/api/properties/{self.listing.id}/').status_code, 400)
        self.client.force_authenticate(self.tenant)
        self.client.patch(f'/api/agreements/{lease.id}/acknowledge/', {'action': 'approve'})
        lease.refresh_from_db()
        self.assertEqual(lease.status, 'pending_advance')

    def test_pending_listing_cannot_be_published_by_landlord(self):
        self.client.force_authenticate(self.owner)
        result = self.client.post('/api/properties/', {
            'title': 'New listing', 'description': 'A quiet street', 'district': 'Lalitpur',
            'rent_amount': 10000, 'verification_status': 'verified', 'landmark': 'Private house number',
        })
        self.assertEqual(result.status_code, 201, result.data)
        self.assertEqual(result.data['verification_status'], 'pending')
        url = f"/api/properties/{result.data['id']}/"
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get('/api/properties/?search=New+listing').data['count'], 0)
        self.client.force_authenticate(self.tenant)
        self.assertEqual(self.client.post('/api/applications/', {'property': result.data['id']}).status_code, 400)

    def test_public_details_hide_private_fields(self):
        self.listing.landmark = 'Private house number'
        self.listing.lalpurja_doc_url = 'Ownership document'
        self.listing.save()
        url = f'/api/properties/{self.listing.id}/'
        self.client.force_authenticate(None)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        for private in ['Private house number', 'Ownership document', self.owner.email]:
            self.assertNotIn(private, str(response.data))
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.get(url).data['landmark'], 'Private house number')

    def test_withdraw_and_reapply(self):
        pending = Application.objects.get(status='pending')
        self.assertEqual(self.client.patch(f'/api/applications/{pending.pk}/withdraw/').status_code, 200)
        self.assertEqual(self.client.post('/api/applications/', {'property': pending.property_id}).status_code, 201)

    def test_other_users_cannot_read_or_send_in_private_chat(self):
        url = f'/api/chat/conversations/{Conversation.objects.get().pk}/messages/'
        self.assertEqual(len(self.client.get(url).data), 2)
        self.assertEqual(self.client.post(url, {'content': 'Thank you!'}).status_code, 201)
        self.client.force_authenticate(User.objects.create_user('other@example.test'))
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, {'content': 'Hello'}).status_code, 404)

    def test_utility_bill_and_receipt_access(self):
        bill = UtilityBill.objects.get()
        receipt = RentPayment.objects.first()
        for url in (f'/api/utilities/bills/{bill.id}/pdf/', f'/api/rent-payments/{receipt.id}/receipt/'):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.content.startswith(b'%PDF'))
        other = User.objects.create_user('other@example.test', role='landlord')
        self.client.force_authenticate(other)
        self.assertEqual(self.client.get(f'/api/utilities/bills/{bill.id}/pdf/').status_code, 404)
        self.assertEqual(self.client.post('/api/utilities/bills/', {
            'agreement': self.lease.id, 'total_amount': 1500,
            'billing_month': bill.billing_month, 'due_date': bill.due_date,
        }).status_code, 400)
