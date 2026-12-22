from django.urls import reverse
from rest_framework import serializers
from core.photos import PhotoField
from .models import UtilityBill, UtilityMeterReading
from agreements.serializers import AgreementListSerializer

class AgreementOwnerSerializer(serializers.ModelSerializer):
    def validate_agreement(self, value):
        if value.landlord_id != self.context['request'].user.id:
            raise serializers.ValidationError('Choose one of your own agreements.')
        if self.instance and self.instance.agreement_id != value.id:
            raise serializers.ValidationError('An existing record cannot be moved to another agreement.')
        return value


class UtilityMeterReadingSerializer(AgreementOwnerSerializer):
    image_proof = PhotoField(required=False, allow_null=True)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if instance.image_proof:
            data['image_proof'] = reverse('utilitymeterreading-photo', args=[instance.pk])
        return data

    def validate(self, attrs):
        agreement = attrs.get('agreement', getattr(self.instance, 'agreement', None))
        bill = attrs.get('bill', getattr(self.instance, 'bill', None))
        if bill and bill.agreement_id != agreement.id:
            raise serializers.ValidationError({'bill': 'Select a bill belonging to this agreement.'})
        previous = attrs.get('previous_reading', getattr(self.instance, 'previous_reading', 0))
        current = attrs.get('current_reading', getattr(self.instance, 'current_reading', 0))
        if previous < 0 or current < previous:
            raise serializers.ValidationError({'current_reading': 'Readings must be non-negative and cannot decrease.'})
        return attrs

    utility_type_display = serializers.CharField(source='get_utility_type_display', read_only=True)
    
    class Meta:
        model = UtilityMeterReading
        fields = [
            'id', 'agreement', 'bill', 'utility_type', 'utility_type_display',
            'previous_reading', 'current_reading', 'reading_date', 'image_proof',
            'created_at', 'updated_at'
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']

class UtilityBillSerializer(AgreementOwnerSerializer):
    def validate_total_amount(self, value):
        if value <= 0:
            raise serializers.ValidationError('The bill total must be positive.')
        return value

    readings = UtilityMeterReadingSerializer(many=True, read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    agreement_detail = AgreementListSerializer(source='agreement', read_only=True)

    class Meta:
        model = UtilityBill
        fields = [
            'id', 'agreement', 'agreement_detail', 'billing_month', 'total_amount', 'due_date',
            'status', 'status_display', 'readings', 'created_at', 'updated_at'
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']
