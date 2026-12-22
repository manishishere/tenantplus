from decimal import Decimal

from rest_framework import serializers

from properties.models import Property

from .models import Application


class PropertySummarySerializer(serializers.ModelSerializer):
    """Read-only summary for property references."""

    class Meta:
        model = Property
        fields = ('id', 'title', 'district', 'rent_amount', 'landlord')


class TenantSummarySerializer(serializers.Serializer):
    """Read-only summary for tenant references."""

    id = serializers.UUIDField(read_only=True)
    full_name = serializers.CharField(read_only=True)
    email = serializers.EmailField(read_only=True)
    phone = serializers.CharField(read_only=True)
    is_verified = serializers.BooleanField(read_only=True)


class ApplicationListSerializer(serializers.ModelSerializer):
    """Read-only serializer for application listings."""

    property = PropertySummarySerializer(read_only=True)
    tenant = TenantSummarySerializer(read_only=True)

    class Meta:
        model = Application
        fields = ('id', 'property', 'tenant', 'status', 'message', 'offered_rent_amount', 'rejection_reason', 'created_at')


class ApplicationDetailSerializer(serializers.ModelSerializer):
    """Read-only serializer for full application details."""

    property = PropertySummarySerializer(read_only=True)
    tenant = TenantSummarySerializer(read_only=True)

    class Meta:
        model = Application
        fields = ('id', 'property', 'tenant', 'status', 'message', 'offered_rent_amount', 'rejection_reason', 'created_at', 'updated_at')


class ApplicationCreateSerializer(serializers.ModelSerializer):
    """Writable serializer for new applications."""

    property = serializers.PrimaryKeyRelatedField(queryset=Property.objects.select_for_update().filter(landlord__is_active=True))
    offered_rent_amount = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal('0.01'), required=False, allow_null=True)

    class Meta:
        model = Application
        fields = ('property', 'message', 'offered_rent_amount')

    def validate_property(self, value):
        if not value.is_available or value.verification_status != 'verified':
            raise serializers.ValidationError('This property is not available.')
        return value

    def validate(self, attrs):
        request = self.context.get('request')
        tenant = getattr(request, 'user', None)
        property_obj = attrs.get('property')
        if tenant:
            if not tenant.is_verified:
                raise serializers.ValidationError('KYC Verification Required: You must complete identity verification under Settings before submitting rental applications.')
            if property_obj and Application.objects.filter(
                tenant=tenant,
                property=property_obj,
                status__in=(Application.STATUS_PENDING, Application.STATUS_ACCEPTED),
            ).exists():
                raise serializers.ValidationError('You already have an active application for this property.')
        return attrs


class ApplicationStatusUpdateSerializer(serializers.Serializer):
    """Writable serializer for landlord status updates."""

    status = serializers.ChoiceField(choices=(('accepted', 'Accepted'), ('rejected', 'Rejected')))
    reason = serializers.CharField(required=False, allow_blank=True, default='')