from unittest.mock import patch

from django.db import OperationalError
from django.test import TestCase


class ReadinessTests(TestCase):
    def test_empty_but_migrated_database_is_ready(self):
        response = self.client.get('/api/health/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ok'})
        self.assertIn('no-store', response['Cache-Control'])
        self.assertEqual(self.client.post('/api/health/').status_code, 405)

    @patch('core.health.Property.objects.filter', side_effect=OperationalError('private details'))
    def test_failed_database_check_is_sanitized(self, _):
        with self.assertLogs('core.health', level='ERROR'):
            response = self.client.get('/api/health/')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {'status': 'unavailable'})

    def test_private_and_public_responses_are_never_cached(self):
        for path in ['/api/accounts/profile/', '/api/properties/']:
            response = self.client.get(path)
            self.assertIn('private', response['Cache-Control'])
            self.assertIn('no-store', response['Cache-Control'])
