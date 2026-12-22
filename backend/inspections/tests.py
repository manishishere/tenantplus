from io import StringIO

from django.core.management import call_command
from django.test import override_settings
from rest_framework.test import APITestCase

from accounts.models import User
from agreements.models import Agreement
from .models import ConditionChecklist


class ChecklistTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        with override_settings(DEBUG=True):
            call_command('seed_demo', stdout=StringIO())
        cls.agreement = Agreement.objects.get()
        cls.url = f'/api/inspections/checklists/{cls.agreement.id}/move_in/'

    def setUp(self):
        self.client.force_authenticate(self.agreement.tenant)
        self.items = [
            {'id': i, 'status': 'good', 'isContested': False, 'notes': '', 'photoUrl': None}
            for i in range(1, 6)
        ]

    def test_checklist_persists_and_is_separate_by_phase_and_author(self):
        self.items[0]['notes'] = 'Small scuff on the west wall'
        data = {'items': self.items}
        self.assertEqual(self.client.put(self.url, data, format='json').status_code, 200)
        self.assertEqual(self.client.get(self.url).data['items'], self.items)
        self.assertEqual(self.client.get(self.url.replace('move_in', 'move_out')).data['items'], [])
        self.client.force_authenticate(self.agreement.landlord)
        self.assertEqual(self.client.get(self.url).data['items'], [])
        self.client.force_authenticate(User.objects.create_user('elsewhere@example.test'))
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.put(self.url, data, format='json').status_code, 404)

    def test_damaged_item_requires_a_real_image(self):
        self.items[0]['status'] = 'damaged'
        for photo in [None, 'data:image/jpeg;base64,bm90YW5pbWFnZQ==']:
            self.items[0]['photoUrl'] = photo
            response = self.client.put(self.url, {'items': self.items}, format='json')
            self.assertEqual(response.status_code, 400)
        self.assertFalse(ConditionChecklist.objects.exists())
