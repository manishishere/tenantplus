from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from rest_framework import serializers

from core.photos import PhotoField

from agreements.models import Agreement
from properties.models import Property

from .models import MaintenanceImage, MaintenanceRequest


class PropertySummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = Property
        fields = ('id', 'title', 'address', 'landlord')


class MaintenanceImageSerializer(serializers.ModelSerializer):
    image = serializers.SerializerMethodField()

    class Meta:
        model = MaintenanceImage
        fields = ('id', 'image', 'uploaded_at')

    def get_image(self, obj):
        return reverse('maintenance-image', args=[obj.pk]) if obj.image else None


class MaintenanceRequestListSerializer(serializers.ModelSerializer):
    property = PropertySummarySerializer(read_only=True)

    class Meta:
        model = MaintenanceRequest
        fields = ('id', 'ticket_no', 'property', 'title', 'priority', 'status', 'created_at')


class MaintenanceRequestDetailSerializer(serializers.ModelSerializer):
    images = MaintenanceImageSerializer(many=True, read_only=True)
    history_trail = serializers.SerializerMethodField()

    class Meta:
        model = MaintenanceRequest
        fields = (
            'id',
            'property',
            'tenant',
            'title',
            'description',
            'priority',
            'status',
            'ticket_no',
            'created_at',
            'updated_at',
            'images',
            'history_trail',
        )

    def get_history_trail(self, obj):
        return [
            {
                'status': entry.status,
                'priority': entry.priority,
                'changed_by': (entry.history_user.full_name or entry.history_user.role.title())
                if entry.history_user else 'System',
                'timestamp': entry.history_date.isoformat(),
                'change_type': entry.history_type,
            }
            for entry in obj.history.select_related('history_user').order_by('history_date')
        ]


class MaintenanceRequestCreateSerializer(serializers.ModelSerializer):
    property = serializers.PrimaryKeyRelatedField(queryset=Property.objects.select_related('landlord'))
    priority = serializers.ChoiceField(choices=MaintenanceRequest.PRIORITY_CHOICES, required=False, default=MaintenanceRequest.PRIORITY_MEDIUM)

    class Meta:
        model = MaintenanceRequest
        fields = ('property', 'title', 'description', 'priority')

    def validate(self, attrs):
        files = self.context['request'].FILES
        uploads = files.getlist('images') + files.getlist('images[]')
        if len(uploads) > 5:
            raise serializers.ValidationError('Attach up to five photos per ticket.')
        field = PhotoField()
        attrs['images'] = [field.run_validation(upload) for upload in uploads]
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        photos = validated_data.pop('images')
        ticket = super().create(validated_data)
        for photo in photos:
            MaintenanceImage.objects.create(request=ticket, image=photo)
        return ticket

    def validate_property(self, value):
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if not Agreement.objects.filter(
            tenant=user,
            property=value,
            status=Agreement.STATUS_ACTIVE,
            start_date__lte=timezone.localdate(), end_date__gte=timezone.localdate(),
        ).exists():
            raise serializers.ValidationError(
                'You can only file maintenance requests for properties you currently rent under an active lease agreement.'
            )
        return value


class MaintenanceStatusUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=MaintenanceRequest.STATUS_CHOICES, required=False)
    priority = serializers.ChoiceField(choices=MaintenanceRequest.PRIORITY_CHOICES, required=False)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError('At least one field must be provided.')
        return attrs


class MaintenanceRequestUpdateSerializer(serializers.Serializer):
    title = serializers.CharField(required=False, max_length=150)
    description = serializers.CharField(required=False)
    priority = serializers.ChoiceField(choices=MaintenanceRequest.PRIORITY_CHOICES, required=False)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError('At least one field must be provided.')
        return attrs
