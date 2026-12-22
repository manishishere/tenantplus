from contextlib import closing
from datetime import timedelta
from io import BytesIO
from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from PIL import Image
from rest_framework.test import APITestCase

from accounts.models import User
from agreements.models import Agreement
from applications.models import Application
from properties.models import Property

from .models import MaintenanceImage, MaintenanceRequest


def photo():
    buffer = BytesIO()
    Image.new('RGB', (2, 2), 'blue').save(buffer, format='PNG')
    return SimpleUploadedFile('tap.png', buffer.getvalue(), content_type='image/png')


@override_settings(DEBUG=True)
class MaintenanceTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user('owner@example.test', role='landlord', full_name='Owner')
        cls.tenant = User.objects.create_user('resident@example.test', full_name='Resident')
        cls.outsider = User.objects.create_user('other@example.test', role='landlord')
        cls.home = Property.objects.create(title='Flat', landlord=cls.owner, rent_amount=10000)
        application = Application.objects.create(tenant=cls.tenant, property=cls.home, status='accepted')
        today = timezone.localdate()
        cls.lease = Agreement.objects.create(
            landlord=cls.owner, tenant=cls.tenant, property=cls.home, application=application,
            rent_amount=10000, start_date=today, end_date=today + timedelta(days=30),
        )

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.settings_dir = override_settings(MEDIA_ROOT=directory.name)
        self.settings_dir.enable()
        self.addCleanup(self.settings_dir.disable)
        self.client.force_authenticate(self.tenant)
        self.payload = {'property': self.home.pk, 'title': 'Kitchen tap', 'description': 'Drips all night.'}
        self.url = '/api/maintenance/'

    def test_tenant_opens_and_owner_resolves_ticket(self):
        result = self.client.post(self.url, self.payload)
        self.assertEqual(result.status_code, 201, result.data)
        path = f"{self.url}{result.data['id']}/"
        self.assertEqual(self.client.patch(path, {'status': 'resolved'}).status_code, 400)
        self.assertEqual(self.client.patch(path, {'title': 'Leaky tap'}).status_code, 200)
        self.client.force_authenticate(self.owner)
        updated = self.client.patch(path, {'status': 'resolved', 'priority': 'high'})
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(updated.data['history_trail'][-1]['changed_by'], 'Owner')
        self.assertEqual(len(updated.data['history_trail']), 3)
        self.client.force_authenticate(self.tenant)
        self.assertEqual(self.client.get(path).data['status'], 'resolved')
        self.assertEqual(self.client.patch(path, {'priority': 'low'}).status_code, 400)
        self.client.force_authenticate(self.outsider)
        self.assertEqual(self.client.get(self.url).data['count'], 0)
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.patch(path, {'status': 'pending'}).status_code, 404)

    def test_only_current_tenant_can_open_ticket(self):
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.post(self.url, self.payload).status_code, 403)
        self.client.force_authenticate(User.objects.create_user('elsewhere@example.test'))
        self.assertEqual(self.client.post(self.url, self.payload).status_code, 400)
        self.client.force_authenticate(self.tenant)
        self.lease.end_date = timezone.localdate() - timedelta(days=1)
        self.lease.save()
        self.assertEqual(self.client.post(self.url, self.payload).status_code, 400)

    def test_photos_are_served_only_with_permission(self):
        result = self.client.post(self.url, dict(self.payload, images=[photo(), photo()]))
        self.assertEqual(result.status_code, 201, result.data)
        self.assertEqual(len(result.data['images']), 2)
        path = result.data['images'][0]['image']
        self.assertTrue(path.startswith('/api/maintenance/images/'))
        for user in [self.tenant, self.owner]:
            self.client.force_authenticate(user)
            with closing(self.client.get(path)) as response:
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response['Content-Type'], 'image/png')
                self.assertIn('no-store', response['Cache-Control'])
                self.assertEqual(b''.join(response.streaming_content), photo().read())
        self.client.force_authenticate(self.outsider)
        self.assertEqual(self.client.get(path).status_code, 404)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(path).status_code, 401)
        self.assertEqual(self.client.get(MaintenanceImage.objects.first().image.url).status_code, 404)

    def test_invalid_attachments_do_not_leave_partial_tickets(self):
        for files in [
            [photo(), SimpleUploadedFile('bad.png', b'not an image', content_type='image/png')],
            [photo() for _ in range(6)],
            [SimpleUploadedFile('huge.jpg', b'x' * (5 * 1024 * 1024 + 1))],
        ]:
            result = self.client.post(self.url, dict(self.payload, images=files))
            self.assertEqual(result.status_code, 400)
        self.assertFalse(MaintenanceRequest.objects.exists())
        self.assertFalse(MaintenanceImage.objects.exists())
