from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIRequestFactory, APITestCase, force_authenticate


from .models import EmailVerificationOTP, PasswordResetToken
from .views import RegisterView, ResendOTPView, VerifyEmailView


class AccountsModelTests(TestCase):
    """Validate the custom user and password reset token model behavior."""

    def test_create_user_hashes_password(self):
        """A created user should store a hashed password and not the raw password."""
        user = get_user_model().objects.create_user(
            email='tenant@example.com',
            password='Unique-Sample-73',
            full_name='Test Tenant',
            role='tenant',
        )
        self.assertTrue(user.check_password('Unique-Sample-73'))
        self.assertNotEqual(user.password, 'Unique-Sample-73')

    def test_password_reset_token_expiration(self):
        """A token should be marked expired once its lifetime has passed."""
        user = get_user_model().objects.create_user(
            email='landlord@example.com',
            password='Unique-Sample-73',
            full_name='Test Landlord',
            role='landlord',
        )
        token = PasswordResetToken.objects.create(user=user, token='reset-token-123')
        token.created_at = timezone.now() - timedelta(minutes=31)
        token.save(update_fields=['created_at'])
        self.assertTrue(token.is_expired())

    def test_create_user_defaults_to_tenant_role(self):
        """A newly created user should inherit the default tenant role."""
        user = get_user_model().objects.create_user(
            email='new-user@example.com',
            password='Unique-Sample-73',
            full_name='New User',
        )
        self.assertEqual(user.role, 'tenant')


class RegisterSerializerTests(TestCase):
    """Validate public registration role handling."""

    def test_register_serializer_accepts_tenant_and_landlord_roles(self):
        """Registration should accept tenant and landlord roles."""
        from .serializers import RegisterSerializer

        tenant_serializer = RegisterSerializer(data={
            'full_name': 'Tenant User',
            'email': 'tenant2@example.com',
            'phone': '1234567890',
            'password': 'Unique-Sample-73',
            'password2': 'Unique-Sample-73',
            'role': 'tenant',
        })
        landlord_serializer = RegisterSerializer(data={
            'full_name': 'Landlord User',
            'email': 'landlord2@example.com',
            'phone': '1234567890',
            'password': 'Unique-Sample-73',
            'password2': 'Unique-Sample-73',
            'role': 'landlord',
        })

        self.assertTrue(tenant_serializer.is_valid(), tenant_serializer.errors)
        self.assertTrue(landlord_serializer.is_valid(), landlord_serializer.errors)

    def test_register_serializer_normalizes_tentant_typo(self):
        """Registration should treat the common tentant typo as tenant."""
        from .serializers import RegisterSerializer

        serializer = RegisterSerializer(data={
            'full_name': 'Tenant Typo',
            'email': 'tenant-typo@example.com',
            'phone': '1234567890',
            'password': 'Unique-Sample-73',
            'password2': 'Unique-Sample-73',
            'role': 'tentant',
        })

        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data['role'], 'tenant')

    def test_register_serializer_rejects_admin_role(self):
        """Registration should not allow admin signup."""
        from .serializers import RegisterSerializer

        serializer = RegisterSerializer(data={
            'full_name': 'Admin User',
            'email': 'admin2@example.com',
            'phone': '1234567890',
            'password': 'Unique-Sample-73',
            'password2': 'Unique-Sample-73',
            'role': 'admin',
        })

        self.assertFalse(serializer.is_valid())
        self.assertIn('role', serializer.errors)


class EmailVerificationOTPTests(TestCase):
    """Validate the email verification OTP model and views."""

    def setUp(self):
        self.factory = APIRequestFactory()
        self.user = get_user_model().objects.create_user(
            email='verify@example.com',
            password='Unique-Sample-73',
            full_name='Verify User',
            role='tenant',
        )

    def test_email_verification_otp_expiration(self):
        """OTP should expire after ten minutes."""
        otp = EmailVerificationOTP.objects.create(user=self.user, otp='123456')
        otp.created_at = timezone.now() - timedelta(minutes=11)
        otp.save(update_fields=['created_at'])
        self.assertTrue(otp.is_expired())

    @patch('accounts.views._send_verification_otp_email')
    def test_register_view_creates_email_verification_otp(self, mocked_send_email):
        """Registration should create and send an email verification OTP."""
        mocked_send_email.return_value = True
        request = self.factory.post(
            '/api/accounts/register/',
            {
                'full_name': 'New Tenant',
                'email': 'new-tenant@example.com',
                'phone': '1234567890',
                'password': 'Unique-Sample-73',
                'password2': 'Unique-Sample-73',
                'role': 'tenant',
            },
            format='json',
        )

        response = RegisterView.as_view()(request)

        self.assertEqual(response.status_code, 201)
        created_user = get_user_model().objects.get(email='new-tenant@example.com')
        otp = EmailVerificationOTP.objects.filter(user=created_user).latest('created_at')
        self.assertEqual(len(otp.otp), 6)
        self.assertTrue(otp.otp.isdigit())
        mocked_send_email.assert_called_once()

    def test_verify_email_view_marks_user_verified(self):
        """Valid OTP should mark the email and OTP as verified/used."""
        otp_record = EmailVerificationOTP.objects.create(user=self.user, otp='123456')
        request = self.factory.post('/api/accounts/verify-email/', {'otp': '123456'}, format='json')
        force_authenticate(request, user=self.user)

        response = VerifyEmailView.as_view()(request)

        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        otp_record.refresh_from_db()
        self.assertTrue(self.user.is_email_verified)
        self.assertTrue(otp_record.is_used)

    def test_resend_otp_invalidates_previous_unused_otps(self):
        """Resending should invalidate old unused OTPs and create a new one."""
        EmailVerificationOTP.objects.create(user=self.user, otp='111111')
        old_otp = EmailVerificationOTP.objects.create(user=self.user, otp='222222')
        request = self.factory.post('/api/accounts/resend-otp/', {})
        force_authenticate(request, user=self.user)

        response = ResendOTPView.as_view()(request)

        self.assertEqual(response.status_code, 200)
        old_otp.refresh_from_db()
        self.assertTrue(old_otp.is_used)
        self.assertEqual(EmailVerificationOTP.objects.filter(user=self.user).count(), 3)

    def test_resend_otp_rejects_verified_users(self):
        """Verified users should not receive a new OTP."""
        self.user.is_email_verified = True
        self.user.save(update_fields=['is_email_verified'])
        request = self.factory.post('/api/accounts/resend-otp/', {})
        force_authenticate(request, user=self.user)

        response = ResendOTPView.as_view()(request)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data['detail'], 'Email is already verified.')


class AccountFlowTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.password = 'A-secret-test-847'
        self.payload = {
            'full_name': 'Pema Test', 'role': 'tenant', 'email': 'Pema@example.test',
            'password': self.password, 'password2': self.password,
        }

    def post(self, path, data=None):
        return self.client.post(f'/api/accounts/{path}/', data or {}, format='json')

    def register(self):
        response = self.post('register', self.payload)
        self.assertEqual(response.status_code, 201, response.data)
        self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + response.data['tokens']['access'])
        return get_user_model().objects.get(email='pema@example.test')

    def test_signup_requires_unique_email_and_valid_role_even_if_unverified(self):
        user = self.register()
        result = self.post('register', dict(self.payload, role='admin', full_name='Different'))
        self.assertEqual(result.status_code, 400)
        self.assertIn('role', result.data)
        self.assertIn('email', result.data)
        user.refresh_from_db()
        self.assertEqual((user.role, user.full_name), ('tenant', 'Pema Test'))

    def test_password_validators_run_on_registration(self):
        result = self.post('register', dict(self.payload, password='secret123', password2='secret123'))
        self.assertEqual(result.status_code, 400)
        self.assertIn('password', result.data)

    def test_verification_is_required_and_code_is_single_use(self):
        user = self.register()
        user.email_otps.update(otp='477230')
        self.assertEqual(self.client.get('/api/accounts/profile/').status_code, 200)
        self.assertEqual(self.client.get('/api/applications/').status_code, 403)
        self.assertEqual(self.post('verify-email', {'otp': '123456'}).status_code, 400)
        response = self.post('resend-otp')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('code', response.data)
        otp = user.email_otps.get(is_used=False).otp
        self.assertIn(otp, mail.outbox[-1].body)
        self.assertEqual(self.post('verify-email', {'otp': otp}).status_code, 200)
        self.assertEqual(self.post('verify-email', {'otp': otp}).status_code, 400)
        self.assertEqual(self.client.get('/api/applications/').status_code, 200)

    def test_email_change_uses_separate_code_and_checks_new_address(self):
        user = self.register()
        self.post('verify-email', {'otp': user.email_otps.get().otp})
        change = {'new_email': 'new@example.test'}
        self.assertEqual(self.post('request-email-change', change).status_code, 200)
        self.assertEqual(mail.outbox[-1].to, [change['new_email']])
        code = user.email_otps.get(is_used=False).otp
        self.assertEqual(self.post('verify-email', {'otp': code}).status_code, 400)
        self.assertEqual(self.post('confirm-email-change', dict(change, otp=code)).status_code, 200)
        user.refresh_from_db()
        self.assertEqual(user.email, change['new_email'])

    def test_refresh_rotates_cookie_and_logout_revokes_it(self):
        self.register()
        first = self.client.cookies['refresh_token'].value
        rotated = self.post('token/refresh')
        self.assertEqual(rotated.status_code, 200)
        second = self.client.cookies['refresh_token'].value
        self.assertNotEqual(first, second)
        self.client.cookies['refresh_token'] = first
        self.assertEqual(self.post('token/refresh').status_code, 401)
        self.client.cookies['refresh_token'] = second
        self.assertEqual(self.post('logout').status_code, 204)
        self.client.cookies['refresh_token'] = second
        self.assertEqual(self.post('token/refresh').status_code, 401)

    def test_password_reset_revokes_sessions_and_token(self):
        user = self.register()
        result = self.post('password-reset/request', {'email': user.email})
        self.assertEqual(result.status_code, 200)
        token = mail.outbox[-1].body.split('\n\n')[2]
        self.assertNotEqual(PasswordResetToken.objects.get().token, token)
        new_password = 'New-Test-Password-890!'
        reset = {'token': token, 'new_password': new_password, 'new_password2': new_password}
        self.assertEqual(self.post('password-reset/confirm', reset).status_code, 200)
        self.assertEqual(self.post('password-reset/confirm', reset).status_code, 400)
        self.assertEqual(self.post('token/refresh').status_code, 401)
        self.assertEqual(self.client.get('/api/accounts/profile/').status_code, 401)
        self.assertEqual(self.post('login', {'email': user.email, 'password': new_password}).status_code, 200)

    def test_only_admin_can_send_diagnostic_mail(self):
        target = {'email': 'mail@example.test'}
        self.assertEqual(self.post('test-email', target).status_code, 401)
        user = self.register()
        self.post('verify-email', {'otp': user.email_otps.get().otp})
        self.assertEqual(self.post('test-email', target).status_code, 403)
        self.assertEqual(len(mail.outbox), 1)
        self.client.force_authenticate(get_user_model().objects.create_superuser('admin@example.test'))
        self.assertEqual(self.post('test-email', target).status_code, 200)
        self.assertEqual(len(mail.outbox), 2)


class AdminReportingTests(APITestCase):
    """Admin directory and dashboard figures stay correct in a fixed number of queries."""

    def setUp(self):
        from .models import UserDocument
        User = get_user_model()
        self.client.force_authenticate(User.objects.create_superuser('admin@example.test'))
        for i in range(3):
            user = User.objects.create_user(email=f't{i}@example.test', full_name=f'T{i}', role='tenant')
            UserDocument.objects.create(user=user, status='approved')
            UserDocument.objects.create(user=user, status='pending' if i == 0 else 'rejected')
        User.objects.create_user(email='l@example.test', full_name='L', role='landlord', is_verified=True)

    def test_user_directory_counts_documents_without_per_user_queries(self):
        with self.assertNumQueries(1):
            # Authentication is forced, so the only query is the directory itself.
            response = self.client.get('/api/accounts/users/')
        self.assertEqual(response.status_code, 200)
        rows = {row['email']: row for row in response.data}
        self.assertEqual(rows['t0@example.test']['doc_count'], 2)
        self.assertTrue(rows['t0@example.test']['has_pending_kyc'])
        self.assertFalse(rows['t1@example.test']['has_pending_kyc'])
        self.assertEqual(rows['l@example.test']['doc_count'], 0)

    def test_admin_dashboard_metrics(self):
        response = self.client.get('/api/accounts/admin/dashboard/')
        self.assertEqual(response.status_code, 200)
        metrics = response.data['metrics']
        self.assertEqual(metrics['total_users'], 5)
        self.assertEqual(metrics['tenants_count'], 3)
        self.assertEqual(metrics['landlords_count'], 1)
        self.assertEqual(metrics['pending_kyc_count'], 1)
        self.assertEqual(metrics['verified_users_count'], get_user_model().objects.filter(is_verified=True).count())
        self.assertEqual((metrics['total_properties'], metrics['rented_properties']), (0, 0))
        self.assertEqual(metrics['total_payments_count'], 0)
