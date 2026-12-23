import logging
import secrets

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.core.mail import send_mail
from django.db import transaction, models as db_models
from django.utils import timezone
from django.utils.crypto import salted_hmac
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.throttling import UserRateThrottle
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from rest_framework.decorators import api_view, permission_classes
from core.permissions import IsAdminUser
from .models import EmailVerificationOTP, PasswordResetToken, UserDocument
from .serializers import (
    ChangePasswordSerializer,
    LoginSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    RegisterSerializer,
    UpdateProfileSerializer,
    UserDocumentSerializer,
    UserProfileSerializer,
)

User = get_user_model()
logger = logging.getLogger(__name__)


class CodeThrottle(UserRateThrottle):
    scope = 'email-code'
    rate = '10/minute'


class EmailThrottle(UserRateThrottle):
    scope = 'email-send'
    rate = '5/minute'


def _send_verification_otp_email(user, otp, new_email=None):
    """Use the configured mail backend. Never return a code to the browser."""
    subject = 'Confirm your new TenantPlus email' if new_email else 'Verify your TenantPlus account'
    try:
        return send_mail(
            subject,
            f"Hello {user.full_name},\n\nYour TenantPlus verification code is {otp}. "
            "It expires in 10 minutes.\n\nThe TenantPlus team",
            settings.DEFAULT_FROM_EMAIL,
            [new_email or user.email],
        ) == 1
    except Exception:
        logger.exception('Verification email delivery failed.')
        return False


@transaction.atomic
def _create_email_verification_otp(user, new_email=None):
    User.objects.select_for_update().get(pk=user.pk)
    EmailVerificationOTP.objects.filter(user=user, is_used=False).update(is_used=True)
    otp = str(secrets.randbelow(900000) + 100000)
    EmailVerificationOTP.objects.create(user=user, pending_email=new_email, otp=otp)
    return otp


def _consume_otp(user, otp, pending_email=None):
    record = EmailVerificationOTP.objects.select_for_update().filter(
        user=user, pending_email=pending_email, is_used=False,
    ).order_by('-created_at').first()
    if not record or record.is_expired() or record.otp != otp:
        return False
    return EmailVerificationOTP.objects.filter(pk=record.pk, is_used=False).update(is_used=True) == 1


def _set_refresh_cookie(response, refresh):
    response.set_cookie(
        'refresh_token', str(refresh), httponly=True,
        samesite='None' if settings.COOKIE_SECURE else 'Lax',
        secure=settings.COOKIE_SECURE,
        max_age=int(settings.SIMPLE_JWT['REFRESH_TOKEN_LIFETIME'].total_seconds()),
    )
    return response


def _build_token_response(user, status_code=status.HTTP_200_OK):
    """Issue an access token and store the refresh token in an httpOnly cookie."""
    refresh = RefreshToken.for_user(user)
    response = Response(
        {
            'tokens': {
                'access': str(refresh.access_token),
            },
            'user': UserProfileSerializer(user).data,
        },
        status=status_code,
    )
    return _set_refresh_cookie(response, refresh)


class RegisterView(APIView):
    """Create a new account. Existing users resume verification by signing in."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [EmailThrottle]

    def post(self, request, *args, **kwargs):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            user = serializer.save()
            otp = _create_email_verification_otp(user)
        if not _send_verification_otp_email(user, otp):
            return Response(
                {'detail': 'Account created, but email delivery failed. Sign in to resend the code.'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return _build_token_response(user, status_code=status.HTTP_201_CREATED)


class LoginView(APIView):
    """Authenticate a user and issue JWT access and refresh tokens."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request, *args, **kwargs):
        """Validate user credentials and return a token pair."""
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data['email']
        password = serializer.validated_data['password']
        # Existing accounts may predate lowercased registration addresses.
        stored_email = User.objects.filter(email__iexact=email).values_list('email', flat=True).first()
        user = authenticate(request, email=stored_email or email, password=password)
        if user is None:
            return Response({'detail': 'Invalid email or password.'}, status=status.HTTP_401_UNAUTHORIZED)
        if not user.is_active:
            return Response({'detail': 'Account is disabled.'}, status=status.HTTP_403_FORBIDDEN)

        return _build_token_response(user)


class TokenRefreshCookieView(APIView):
    """Issue a new access token from the refresh token stored in an httpOnly cookie."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request, *args, **kwargs):
        refresh_token = request.COOKIES.get('refresh_token')
        if not refresh_token:
            return Response({'detail': 'Refresh token not found.'}, status=status.HTTP_401_UNAUTHORIZED)

        try:
            with transaction.atomic():
                refresh = RefreshToken(refresh_token)
                user = JWTAuthentication().get_user(refresh)
                refresh.blacklist()
                rotated = RefreshToken.for_user(user)
        except (TokenError, KeyError, AuthenticationFailed):
            return Response({'detail': 'Refresh token is invalid or expired.'}, status=status.HTTP_401_UNAUTHORIZED)
        return _set_refresh_cookie(Response({'access': str(rotated.access_token)}), rotated)


class LogoutView(APIView):
    """Clear the cookie even if the access or refresh token has already expired."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request, *args, **kwargs):
        token = request.COOKIES.get('refresh_token')
        if token:
            try:
                RefreshToken(token).blacklist()
            except TokenError:
                pass
        response = Response(status=status.HTTP_204_NO_CONTENT)
        response.delete_cookie('refresh_token', samesite='None' if settings.COOKIE_SECURE else 'Lax')
        return response


class ProfileView(APIView):
    """Allow an authenticated user to read and update their profile."""

    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    def get(self, request, *args, **kwargs):
        """Return the authenticated user's public profile data."""
        return Response(UserProfileSerializer(request.user).data, status=status.HTTP_200_OK)

    def put(self, request, *args, **kwargs):
        """Update the authenticated user's editable profile fields."""
        if request.user.is_verified:
            data = request.data
            if 'full_name' in data and data['full_name'] != request.user.full_name:
                return Response(
                    {'detail': 'Your account is KYC Verified by Admin. Official personal identification details cannot be modified.'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            if 'phone' in data and data['phone'] != request.user.phone:
                return Response(
                    {'detail': 'Your account is KYC Verified by Admin. Official contact details cannot be modified.'},
                    status=status.HTTP_400_BAD_REQUEST
                )

        serializer = UpdateProfileSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(UserProfileSerializer(request.user).data, status=status.HTTP_200_OK)


class RequestEmailChangeView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [EmailThrottle]

    def post(self, request):
        new_email = serializers.EmailField(max_length=254).run_validation(request.data.get('new_email')).lower()
        if User.objects.filter(email__iexact=new_email).exists():
            return Response({'detail': 'This address is already in use.'}, status=status.HTTP_400_BAD_REQUEST)
        otp = _create_email_verification_otp(request.user, new_email)
        if not _send_verification_otp_email(request.user, otp, new_email):
            return Response({'detail': 'Could not send the code. Please retry.'}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({'detail': 'Check your new email address for a code.', 'pending_email': new_email})


class ConfirmEmailChangeView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [CodeThrottle]

    @transaction.atomic
    def post(self, request):
        new_email = serializers.EmailField(max_length=254).run_validation(request.data.get('new_email')).lower()
        otp = str(request.data.get('otp', '')).strip()
        if User.objects.filter(email__iexact=new_email).exists():
            return Response({'detail': 'This address is already in use.'}, status=status.HTTP_400_BAD_REQUEST)
        if not _consume_otp(request.user, otp, new_email):
            return Response({'detail': 'Invalid or expired verification code.'}, status=status.HTTP_400_BAD_REQUEST)
        request.user.email = new_email
        request.user.save(update_fields=['email'])
        PasswordResetToken.objects.filter(user=request.user, is_used=False).update(is_used=True)
        return Response({'detail': 'Email address updated.', 'user': UserProfileSerializer(request.user).data})


class ChangePasswordView(APIView):
    """Allow an authenticated user to change their password securely."""

    permission_classes = [IsAuthenticated]

    def post(self, request, *args, **kwargs):
        """Validate the old password and save the new one with hashing."""
        serializer = ChangePasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if not request.user.check_password(serializer.validated_data['old_password']):
            return Response({'detail': 'Old password is incorrect.'}, status=status.HTTP_400_BAD_REQUEST)
        request.user.set_password(serializer.validated_data['new_password'])
        request.user.save(update_fields=['password'])
        PasswordResetToken.objects.filter(user=request.user, is_used=False).update(is_used=True)
        return Response({'detail': 'Password updated successfully.'}, status=status.HTTP_200_OK)


class PasswordResetRequestView(APIView):
    """Send a password reset email to the supplied address without revealing account existence."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [EmailThrottle]

    def post(self, request, *args, **kwargs):
        """Create a one-time reset token and send an email when the account exists."""
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data['email']
        user = User.objects.filter(email__iexact=email, is_active=True).first()
        if user is not None:
            PasswordResetToken.objects.filter(user=user, is_used=False).update(is_used=True)
            token = secrets.token_urlsafe(32)
            PasswordResetToken.objects.create(user=user, token=_reset_digest(token))
            try:
                send_mail(
                    'Reset your TenantPlus password',
                    f"Hello {user.full_name},\n\nPaste this token into the password reset form within "
                    f"30 minutes.\n\n{token}\n\nIgnore this message if you did not request a reset.",
                    settings.DEFAULT_FROM_EMAIL,
                    [user.email],
                )
            except Exception:
                logger.exception('Password reset email delivery failed.')
        return Response({'detail': 'If this email is registered, check your inbox for a reset token.'})


def _reset_digest(token):
    return salted_hmac('accounts.password-reset', token, algorithm='sha256').hexdigest()


class PasswordResetConfirmView(APIView):
    """Allow a user to reset their password using a single-use token."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [CodeThrottle]

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        """Validate the reset token, change the password, and invalidate other tokens."""
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        token_str = serializer.validated_data['token']
        try:
            reset_token = PasswordResetToken.objects.select_for_update().get(token=_reset_digest(token_str))
        except PasswordResetToken.DoesNotExist:
            return Response({'detail': 'Invalid or expired token.'}, status=status.HTTP_400_BAD_REQUEST)
        if reset_token.is_used:
            return Response({'detail': 'This token has already been used.'}, status=status.HTTP_400_BAD_REQUEST)
        if reset_token.is_expired():
            return Response({'detail': 'Token has expired. Please request a new one.'}, status=status.HTTP_400_BAD_REQUEST)

        user = reset_token.user
        user.set_password(serializer.validated_data['new_password'])
        user.save()
        reset_token.is_used = True
        reset_token.save()
        PasswordResetToken.objects.filter(user=user, is_used=False).update(is_used=True)
        return Response({'detail': 'Password reset successful. You can now log in.'}, status=status.HTTP_200_OK)


class VerifyEmailView(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]
    throttle_classes = [CodeThrottle]

    @transaction.atomic
    def post(self, request):
        otp = str(request.data.get('otp', '')).strip()
        if not _consume_otp(request.user, otp):
            return Response({'detail': 'Invalid or expired verification code.'}, status=status.HTTP_400_BAD_REQUEST)
        request.user.is_email_verified = True
        request.user.save(update_fields=['is_email_verified'])
        return Response({'detail': 'Email verified successfully.', 'user': UserProfileSerializer(request.user).data})


class ResendOTPView(APIView):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]
    throttle_classes = [EmailThrottle]

    def post(self, request):
        if request.user.is_email_verified:
            return Response({'detail': 'Email is already verified.'}, status=status.HTTP_400_BAD_REQUEST)
        otp = _create_email_verification_otp(request.user)
        if not _send_verification_otp_email(request.user, otp):
            return Response({'detail': 'Could not send the code. Please retry.'}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({'detail': 'A fresh verification code has been sent.'})


@api_view(['POST'])
@permission_classes([IsAdminUser])
def test_email_view(request):
    target = serializers.EmailField().run_validation(request.data.get('email'))
    try:
        send_mail('TenantPlus email test', 'Your email test worked.', settings.DEFAULT_FROM_EMAIL, [target])
    except Exception:
        return Response({'detail': 'Test email delivery failed.'}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
    return Response({'success': True, 'detail': 'The mail backend accepted the test message.'})


@api_view(['GET'])
@permission_classes([IsAdminUser])
def admin_dashboard(request):
    """Return aggregated platform metrics for the executive admin control center."""
    from properties.models import Property
    from agreements.models import Agreement
    from rent_payments.models import RentPayment
    from disputes.models import Dispute
    from django.db.models import Count, Sum

    # One query per table instead of one per metric.
    users = User.objects.aggregate(
        total=Count('id'),
        tenants=Count('id', filter=db_models.Q(role='tenant')),
        landlords=Count('id', filter=db_models.Q(role='landlord')),
        verified=Count('id', filter=db_models.Q(is_verified=True)),
    )
    total_users = users['total']
    tenants_count = users['tenants']
    landlords_count = users['landlords']
    verified_users_count = users['verified']
    pending_kyc_count = UserDocument.objects.filter(status='pending').count()

    properties = Property.objects.aggregate(
        total=Count('id'),
        available=Count('id', filter=db_models.Q(is_available=True)),
    )
    total_properties = properties['total']
    available_properties = properties['available']
    rented_properties = total_properties - available_properties

    agreements = Agreement.objects.aggregate(
        total=Count('id'),
        active=Count('id', filter=db_models.Q(status='active')),
    )
    total_agreements = agreements['total']
    active_agreements = agreements['active']

    paid = RentPayment.objects.filter(paid_at__isnull=False).aggregate(total=Sum('amount'), count=Count('id'))
    total_rent_collected = paid['total'] or 0
    total_payments_count = paid['count']

    open_disputes_count = Dispute.objects.exclude(status='resolved').count()

    return Response({
        'metrics': {
            'total_users': total_users,
            'tenants_count': tenants_count,
            'landlords_count': landlords_count,
            'verified_users_count': verified_users_count,
            'pending_kyc_count': pending_kyc_count,
            'total_properties': total_properties,
            'available_properties': available_properties,
            'rented_properties': rented_properties,
            'total_agreements': total_agreements,
            'active_agreements': active_agreements,
            'total_rent_collected': float(total_rent_collected),
            'total_payments_count': total_payments_count,
            'open_disputes_count': open_disputes_count,
        }
    }, status=status.HTTP_200_OK)


@api_view(['GET'])
@permission_classes([IsAdminUser])
def user_directory(request):
    """Return filtered user directory list with KYC document status for admin management."""
    role_filter = request.query_params.get('role')
    search_query = request.query_params.get('search', '').strip()

    qs = User.objects.annotate(
        doc_count=db_models.Count('documents', distinct=True),
        pending_doc_count=db_models.Count('documents', filter=db_models.Q(documents__status='pending'), distinct=True),
    ).order_by('-created_at')

    if role_filter in ['tenant', 'landlord', 'admin']:
        qs = qs.filter(role=role_filter)

    if search_query:
        qs = qs.filter(
            db_models.Q(full_name__icontains=search_query) |
            db_models.Q(email__icontains=search_query) |
            db_models.Q(phone__icontains=search_query)
        )

    users_data = []
    for u in qs:
        users_data.append({
            'id': str(u.id),
            'full_name': u.full_name,
            'email': u.email,
            'phone': u.phone,
            'role': u.role,
            'is_verified': u.is_verified,
            'is_email_verified': u.is_email_verified,
            'is_active': u.is_active,
            'is_staff': u.is_staff,
            'created_at': u.created_at,
            'doc_count': u.doc_count,
            'has_pending_kyc': u.pending_doc_count > 0,
        })

    return Response(users_data, status=status.HTTP_200_OK)


@api_view(['GET'])
@permission_classes([IsAdminUser])
def admin_kyc_list(request):
    """List submitted KYC documents for admin review (one latest document per user)."""
    docs = UserDocument.objects.select_related('user').order_by('-created_at')
    
    seen_users = set()
    unique_docs = []
    for doc in docs:
        if doc.user_id not in seen_users:
            seen_users.add(doc.user_id)
            unique_docs.append(doc)

    result = []
    for doc in unique_docs:
        result.append({
            'id': doc.id,
            'user_id': str(doc.user.id),
            'user_email': doc.user.email,
            'user_full_name': doc.user.full_name,
            'user_phone': doc.user.phone,
            'user_role': doc.user.role,
            'gender': doc.gender,
            'father_name': doc.father_name,
            'mother_name': doc.mother_name,
            'spouse_name': doc.spouse_name,
            'permanent_address': doc.permanent_address,
            'temporary_address': doc.temporary_address,
            'emergency_contact_name': doc.emergency_contact_name,
            'emergency_contact_phone': doc.emergency_contact_phone,
            'user_photo': doc.user_photo,
            'doc_type': doc.doc_type,
            'doc_number': doc.doc_number,
            'doc_url': doc.doc_url,
            'back_doc_url': doc.back_doc_url,
            'house_doc_url': doc.house_doc_url,
            'electricity_bill_url': doc.electricity_bill_url,
            'status': doc.status,
            'rejection_reason': doc.rejection_reason,
            'created_at': doc.created_at,
            'verified_at': doc.verified_at,
        })
    return Response(result, status=status.HTTP_200_OK)


@api_view(['POST'])
@permission_classes([IsAdminUser])
def admin_kyc_review(request):
    """Approve or reject a submitted user KYC document."""
    doc_id = request.data.get('document_id')
    action = request.data.get('action')

    doc = UserDocument.objects.filter(id=doc_id).first()
    if not doc:
        return Response({'detail': 'KYC document record not found.'}, status=status.HTTP_404_NOT_FOUND)

    if action == 'approve':
        doc.status = 'approved'
        doc.rejection_reason = None
        doc.verified_at = timezone.now()
        doc.save()
        user = doc.user
        user.is_verified = True
        user.save(update_fields=['is_verified'])

        # Send automated email notification to user
        try:
            from django.core.mail import send_mail
            send_mail(
                subject='TenantPlus — Congratulations! KYC Identity Verification Approved',
                message=(
                    f"Hello {user.full_name},\n\n"
                    "Great news! Your Statutory KYC Identity Verification documents have been reviewed and officially APPROVED by Platform Administration.\n\n"
                    "Your account now has a verified badge on TenantPlus.\n\n"
                    "You can now create rental property listings, submit applications, and execute legal lease agreements.\n\n"
                    "— TenantPlus Compliance Team"
                ),
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[user.email],
                fail_silently=True
            )
        except Exception as e:
            print(f"Error sending KYC approval email: {e}")

        return Response({'detail': f'KYC document for {user.full_name or user.email} approved successfully.', 'status': 'approved'})

    elif action == 'reject':
        rejection_reason = request.data.get('rejection_reason', '').strip() or 'Document details did not match statutory verification guidelines.'
        doc.status = 'rejected'
        doc.rejection_reason = rejection_reason
        doc.save()
        user = doc.user
        user.is_verified = False
        user.save(update_fields=['is_verified'])

        # Send automated rejection email notification to user with reason
        try:
            from django.core.mail import send_mail
            send_mail(
                subject='TenantPlus — Action Required: KYC Verification Status Update',
                message=(
                    f"Hello {user.full_name},\n\n"
                    "Your recent Statutory KYC Verification submission has been reviewed by Platform Administration.\n\n"
                    "Status: REJECTED\n"
                    f"Reason for Rejection:\n» {rejection_reason}\n\n"
                    "What to do next:\n"
                    f"Please log into your TenantPlus account at {settings.FRONTEND_URL}/dashboard/settings\n"
                    "Update your personal details or re-upload clear identity photos, and click 'Save & Re-submit Statutory KYC Profile'.\n\n"
                    "— TenantPlus Compliance Team"
                ),
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[user.email],
                fail_silently=True
            )
        except Exception as e:
            print(f"Error sending KYC rejection email: {e}")

        return Response({'detail': f'KYC document for {user.full_name or user.email} rejected.', 'status': 'rejected', 'rejection_reason': rejection_reason})
    else:
        return Response({'detail': 'Invalid action. Must be "approve" or "reject".'}, status=status.HTTP_400_BAD_REQUEST)


@api_view(['POST'])
@permission_classes([IsAdminUser])
def admin_toggle_user_status(request):
    """Toggle user active/disabled status."""
    user_id = request.data.get('user_id')
    target_user = User.objects.filter(id=user_id).first()
    if not target_user:
        return Response({'detail': 'User account not found.'}, status=status.HTTP_404_NOT_FOUND)

    if target_user.is_superuser:
        return Response({'detail': 'Cannot deactivate superuser accounts.'}, status=status.HTTP_400_BAD_REQUEST)

    target_user.is_active = not target_user.is_active
    target_user.save(update_fields=['is_active'])
    status_str = 'activated' if target_user.is_active else 'deactivated'
    return Response({'detail': f'User account {target_user.email} was {status_str}.', 'is_active': target_user.is_active})


@api_view(['GET'])
@permission_classes([IsAdminUser])
def admin_system_health(request):
    """Return live system diagnostic indicators (DB ping, mail backend, Q cluster status)."""
    import time
    from django.db import connection

    db_ok = False
    db_latency_ms = 0
    try:
        t0 = time.time()
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        t1 = time.time()
        db_ok = True
        db_latency_ms = round((t1 - t0) * 1000, 2)
    except Exception as e:
        db_ok = False

    health_data = {
        'status': 'healthy' if db_ok else 'degraded',
        'database': {
            'engine': settings.DATABASES['default']['ENGINE'].split('.')[-1],
            'connected': db_ok,
            'latency_ms': db_latency_ms,
        },
        'environment': {
            'debug': settings.DEBUG,
            'email_backend': settings.EMAIL_BACKEND.split('.')[-1],
            'from_email': getattr(settings, 'DEFAULT_FROM_EMAIL', 'N/A'),
            'q_cluster_sync': getattr(settings, 'Q_CLUSTER_SYNC', True),
        }
    }
    return Response({
        **health_data,
        'health': health_data
    }, status=status.HTTP_200_OK)


@api_view(['GET'])
@permission_classes([IsAdminUser])
def admin_system_activity(request):
    """Return recent platform activity audit items across all modules."""
    from properties.models import Property
    from rent_payments.models import RentPayment

    activity = []

    for u in User.objects.order_by('-created_at')[:5]:
        activity.append({
            'id': f"u_{u.id}",
            'type': 'user_registered',
            'title': f"New {u.role.capitalize()} Registered",
            'detail': f"{u.full_name or u.email} ({u.email})",
            'timestamp': u.created_at,
        })

    for p in Property.objects.order_by('-created_at')[:5]:
        activity.append({
            'id': f"p_{p.id}",
            'type': 'property_created',
            'title': "New Property Listing Created",
            'detail': f"{p.title} ({p.district}) — Rs. {float(p.rent_amount):,.2f}",
            'timestamp': p.created_at,
        })

    for rp in RentPayment.objects.order_by('-paid_at')[:5]:
        if rp.paid_at:
            activity.append({
                'id': f"rp_{rp.id}",
                'type': 'payment_received',
                'title': "Rent Payment Recorded",
                'detail': f"Receipt #{rp.receipt_no} — Rs. {float(rp.amount):,.2f} ({rp.payment_month.strftime('%b %Y')})",
                'timestamp': rp.paid_at,
            })

    activity.sort(key=lambda x: x['timestamp'] if x['timestamp'] else timezone.now(), reverse=True)
    return Response(activity[:12], status=status.HTTP_200_OK)




class DocumentListCreateView(APIView):
    """Allow an authenticated user to list and upload identity documents."""

    permission_classes = [IsAuthenticated]

    def get(self, request, *args, **kwargs):
        """Return the authenticated user's uploaded documents."""
        documents = UserDocument.objects.filter(user=request.user)
        serializer = UserDocumentSerializer(documents, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request, *args, **kwargs):
        """Create or update the document record linked to the authenticated user."""
        if request.user.is_verified:
            return Response({'detail': 'Verified documents cannot be edited.'}, status=status.HTTP_403_FORBIDDEN)
        existing_doc = UserDocument.objects.filter(user=request.user).order_by('-created_at').first()
        if existing_doc:
            serializer = UserDocumentSerializer(existing_doc, data=request.data, partial=True)
            serializer.is_valid(raise_exception=True)
            doc = serializer.save(status='pending', rejection_reason=None)
        else:
            serializer = UserDocumentSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            doc = serializer.save(user=request.user, status='pending')
        return Response(serializer.data, status=status.HTTP_200_OK)


@api_view(['GET', 'POST'])
@permission_classes([AllowAny])
def broadcast_notice_api(request):
    """GET active platform-wide broadcast notice for all users; POST to publish or unpublish (admin only)."""
    from .models import BroadcastNotice

    if request.method == 'GET':
        active = BroadcastNotice.objects.filter(is_active=True).order_by('-created_at').first()
        return Response({'active_notice': active.message if active else ''}, status=status.HTTP_200_OK)

    if request.method == 'POST':
        if not request.user.is_authenticated or request.user.role != 'admin':
            return Response({'detail': 'Only platform administrators can publish broadcast notices.'}, status=status.HTTP_403_FORBIDDEN)

        action = request.data.get('action')
        if action == 'unpublish':
            BroadcastNotice.objects.filter(is_active=True).update(is_active=False)
            return Response({'detail': 'Broadcast notice unpublished.', 'active_notice': ''}, status=status.HTTP_200_OK)

        message = request.data.get('message', '').strip()
        if not message:
            return Response({'detail': 'Broadcast message content cannot be empty.'}, status=status.HTTP_400_BAD_REQUEST)

        # Deactivate older notices and publish the new one
        BroadcastNotice.objects.filter(is_active=True).update(is_active=False)
        new_notice = BroadcastNotice.objects.create(message=message, is_active=True)
        return Response({'detail': 'Broadcast notice published live platform-wide.', 'active_notice': new_notice.message}, status=status.HTTP_201_CREATED)
