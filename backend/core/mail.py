"""Email delivery over HTTPS.

Some hosts (including Render's free tier) block outbound SMTP ports, so
Django's SMTP backend can never connect there. Brevo's transactional API
works over port 443 and can send from a verified single-sender address,
so no domain of one's own is needed.
"""

import json
import logging
import urllib.error
import urllib.request
from email.utils import parseaddr

from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend

logger = logging.getLogger(__name__)

BREVO_URL = 'https://api.brevo.com/v3/smtp/email'


def _contact(address):
    name, email = parseaddr(address)
    return {'email': email, 'name': name} if name else {'email': email}


class BrevoEmailBackend(BaseEmailBackend):
    """Send each message through Brevo's transactional email API."""

    def __init__(self, fail_silently=False, api_key=None, timeout=None, **kwargs):
        super().__init__(fail_silently=fail_silently, **kwargs)
        self.api_key = api_key or settings.BREVO_API_KEY
        self.timeout = timeout or settings.EMAIL_TIMEOUT

    def send_messages(self, email_messages):
        sent = 0
        for message in email_messages:
            try:
                self._send(message)
                sent += 1
            except Exception:
                if not self.fail_silently:
                    raise
                logger.exception('Brevo email delivery failed.')
        return sent

    def _send(self, message):
        recipients = message.recipients()
        if not recipients:
            return
        payload = {
            'sender': _contact(message.from_email or settings.DEFAULT_FROM_EMAIL),
            'to': [_contact(address) for address in message.to] or [_contact(a) for a in recipients],
            'subject': message.subject,
            'textContent': message.body,
        }
        if message.cc:
            payload['cc'] = [_contact(address) for address in message.cc]
        if message.bcc:
            payload['bcc'] = [_contact(address) for address in message.bcc]
        if message.reply_to:
            payload['replyTo'] = _contact(message.reply_to[0])
        for content, mimetype in getattr(message, 'alternatives', []):
            if mimetype == 'text/html':
                payload['htmlContent'] = content

        request = urllib.request.Request(
            BREVO_URL,
            data=json.dumps(payload).encode(),
            headers={
                'api-key': self.api_key,
                'accept': 'application/json',
                'content-type': 'application/json',
            },
            method='POST',
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout):
                pass
        except urllib.error.HTTPError as error:
            # Brevo explains rejections (unverified sender, bad key) in the body.
            detail = error.read().decode(errors='replace')[:500]
            raise RuntimeError(f'Brevo rejected the email ({error.code}): {detail}') from error
