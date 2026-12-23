import io
import json
import urllib.error
from unittest.mock import MagicMock, patch

from django.core.mail import EmailMultiAlternatives, get_connection, send_mail
from django.test import SimpleTestCase, override_settings

BACKEND = 'core.mail.BrevoEmailBackend'


@override_settings(EMAIL_BACKEND=BACKEND, BREVO_API_KEY='test-key', DEFAULT_FROM_EMAIL='TenantPlus <sender@example.test>')
class BrevoEmailBackendTests(SimpleTestCase):
    def sent_request(self, urlopen):
        request = urlopen.call_args.args[0]
        return request, json.loads(request.data)

    @patch('core.mail.urllib.request.urlopen')
    def test_sends_plain_message_over_https(self, urlopen):
        urlopen.return_value.__enter__.return_value = MagicMock()
        self.assertEqual(send_mail('Code', 'Your code is 123456', None, ['Pema <pema@example.test>']), 1)
        request, payload = self.sent_request(urlopen)
        self.assertEqual(request.full_url, 'https://api.brevo.com/v3/smtp/email')
        self.assertEqual(request.get_header('Api-key'), 'test-key')
        self.assertEqual(payload['sender'], {'email': 'sender@example.test', 'name': 'TenantPlus'})
        self.assertEqual(payload['to'], [{'email': 'pema@example.test', 'name': 'Pema'}])
        self.assertEqual((payload['subject'], payload['textContent']), ('Code', 'Your code is 123456'))

    @patch('core.mail.urllib.request.urlopen')
    def test_includes_html_alternative(self, urlopen):
        message = EmailMultiAlternatives('Rent due', 'plain', 'a@example.test', ['b@example.test'])
        message.attach_alternative('<p>html</p>', 'text/html')
        message.send()
        self.assertEqual(self.sent_request(urlopen)[1]['htmlContent'], '<p>html</p>')

    @patch('core.mail.urllib.request.urlopen')
    def test_rejection_reason_is_raised_unless_silent(self, urlopen):
        body = io.BytesIO(b'{"message":"sender not valid"}')
        urlopen.side_effect = urllib.error.HTTPError('u', 400, 'Bad Request', {}, body)
        with self.assertRaisesRegex(RuntimeError, 'sender not valid'):
            send_mail('s', 'b', None, ['x@example.test'])
        urlopen.side_effect = urllib.error.HTTPError('u', 400, 'Bad Request', {}, io.BytesIO(b'no'))
        with self.assertLogs('core.mail', 'ERROR'):
            self.assertEqual(send_mail('s', 'b', None, ['x@example.test'], fail_silently=True), 0)

    def test_settings_select_backend(self):
        self.assertEqual(type(get_connection()).__name__, 'BrevoEmailBackend')
