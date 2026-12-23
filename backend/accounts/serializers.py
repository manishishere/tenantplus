from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from .models import UserDocument

User = get_user_model()


class RegisterSerializer(serializers.ModelSerializer):
    """Validate and create a new tenant or landlord account for public registration."""

    password = serializers.CharField(write_only=True, trim_whitespace=False)
    password2 = serializers.CharField(write_only=True, trim_whitespace=False)
    email = serializers.EmailField(max_length=254)
    role = serializers.CharField(required=False)

    def validate_email(self, value):
        if User.objects.filter(email__iexact=value).exists():
            raise ValidationError('An account with this email already exists. Please sign in to continue.')
        return value.lower()

    def validate_password(self, value):
        validate_password(value)
        return value

    class Meta:
        model = User
        fields = ('full_name', 'email', 'phone', 'password', 'password2', 'role')

    def validate(self, attrs):
        if attrs['password'] != attrs['password2']:
            raise ValidationError({'password2': 'Passwords do not match.'})
        return attrs

    def validate_role(self, value):
        if value == 'tentant':
            value = 'tenant'
        if value == 'admin':
            raise ValidationError('You cannot register as admin.')
        if value not in {'tenant', 'landlord', None}:
            raise ValidationError('Only the tenant or landlord roles are allowed during registration.')
        return value or 'tenant'

    def create(self, validated_data):
        validated_data.pop('password2', None)
        validated_data.setdefault('role', 'tenant')
        password = validated_data.pop('password')
        return User.objects.create_user(password=password, **validated_data)


class LoginSerializer(serializers.Serializer):
    """Validate login payloads for the authentication endpoint."""

    email = serializers.EmailField(write_only=True)
    password = serializers.CharField(write_only=True, trim_whitespace=False)


class UserProfileSerializer(serializers.ModelSerializer):
    """Expose safe read-only profile information to authenticated users."""

    checkout_enabled = serializers.SerializerMethodField()
    kyc_status = serializers.SerializerMethodField()

    def get_checkout_enabled(self, user):
        from rent_payments.esewa import gateway_enabled
        return gateway_enabled()

    def get_kyc_status(self, user):
        if user.is_verified:
            return 'approved'
        return user.documents.order_by('-created_at').values_list('status', flat=True).first()

    class Meta:
        model = User
        fields = ('checkout_enabled', 'kyc_status', 'id', 'full_name', 'email', 'phone', 'role', 'is_email_verified', 'is_verified', 'created_at')
        read_only_fields = fields


class UpdateProfileSerializer(serializers.ModelSerializer):
    """Allow authenticated users to update their profile details."""

    class Meta:
        model = User
        fields = ('full_name', 'phone')


class ChangePasswordSerializer(serializers.Serializer):
    """Validate password change requests for logged-in users."""

    old_password = serializers.CharField(write_only=True, trim_whitespace=False)
    new_password = serializers.CharField(write_only=True, trim_whitespace=False)
    new_password2 = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate_new_password(self, value):
        validate_password(value)
        return value

    def validate(self, attrs):
        if attrs['new_password'] != attrs['new_password2']:
            raise ValidationError({'new_password2': 'New passwords do not match.'})
        return attrs


class UserDocumentSerializer(serializers.ModelSerializer):
    """Validate document submissions for tenancy verification."""

    # Override DRF auto-inferred max_length=500 — these are large base64 Data URLs
    user_photo = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    doc_url = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    back_doc_url = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    house_doc_url = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    electricity_bill_url = serializers.CharField(required=False, allow_blank=True, allow_null=True)

    class Meta:
        model = UserDocument
        fields = (
            'id', 'user', 'gender', 'father_name', 'mother_name', 'spouse_name',
            'permanent_address', 'temporary_address', 'emergency_contact_name', 'emergency_contact_phone',
            'user_photo', 'doc_type', 'doc_number', 'doc_url', 'back_doc_url',
            'house_doc_url', 'electricity_bill_url', 'status', 'rejection_reason', 'verified_at', 'created_at'
        )
        read_only_fields = ('user', 'status', 'rejection_reason', 'verified_at', 'created_at')


class PasswordResetRequestSerializer(serializers.Serializer):
    """Validate the email supplied for password reset requests."""

    email = serializers.EmailField()

    def validate_email(self, value):
        return value.lower()


class PasswordResetConfirmSerializer(serializers.Serializer):
    """Validate password reset confirmation payloads."""

    token = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True, trim_whitespace=False)
    new_password2 = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate_new_password(self, value):
        validate_password(value)
        return value

    def validate(self, attrs):
        if attrs['new_password'] != attrs['new_password2']:
            raise ValidationError({'new_password2': 'New passwords do not match.'})
        return attrs
