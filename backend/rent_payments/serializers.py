from rest_framework import serializers

from agreements.models import Agreement
from utilities.models import UtilityBill

from .models import RentPayment


class AgreementSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = Agreement
        fields = ('id', 'rent_amount', 'start_date', 'end_date', 'status')


class RentPaymentListSerializer(serializers.ModelSerializer):
    agreement = AgreementSummarySerializer(read_only=True)

    class Meta:
        model = RentPayment
        fields = ('id', 'agreement', 'amount', 'payment_month', 'paid_at', 'receipt_no', 'is_late', 'late_fee')


class RentPaymentDetailSerializer(serializers.ModelSerializer):
    agreement = AgreementSummarySerializer(read_only=True)
    total_amount = serializers.SerializerMethodField()

    class Meta:
        model = RentPayment
        fields = (
            'id',
            'agreement',
            'amount',
            'payment_month',
            'bill',
            'paid_at',
            'receipt_no',
            'is_late',
            'late_fee',
            'notes',
            'created_at',
            'total_amount',
        )

    def get_total_amount(self, obj):
        return obj.amount + obj.late_fee


class RentPaymentCreateSerializer(serializers.Serializer):
    # Validate inside the transaction that reserves the month. A browser's
    # amount is only a cross-check, never the source of the amount to charge.
    agreement = serializers.UUIDField()
    payment_month = serializers.DateField()
    bill = serializers.UUIDField(required=False)
    amount = serializers.DecimalField(max_digits=10, decimal_places=2, required=False)
    notes = serializers.CharField(required=False, allow_blank=True, max_length=1000)

    def validate(self, attrs):
        agreement = Agreement.objects.select_for_update().filter(
            pk=attrs['agreement'], tenant=self.context['request'].user, status=Agreement.STATUS_ACTIVE,
        ).first()
        if not agreement:
            raise serializers.ValidationError('Choose an active agreement belonging to you.')

        month = attrs['payment_month'].replace(day=1)
        if not agreement.start_date.replace(day=1) <= month <= agreement.end_date.replace(day=1):
            raise serializers.ValidationError('Choose a billing month within this lease.')

        bills = list(UtilityBill.objects.select_for_update().filter(
            agreement=agreement, billing_month__year=month.year, billing_month__month=month.month,
        )[:2])
        if len(bills) > 1:
            raise serializers.ValidationError('There are multiple bills for this month. Contact the landlord.')
        bill = bills[0] if bills else None
        if 'bill' in attrs and (not bill or attrs['bill'] != bill.pk):
            raise serializers.ValidationError('The bill does not match this agreement and billing month.')
        if bill and bill.status == UtilityBill.STATUS_PAID:
            raise serializers.ValidationError('This bill has already been paid.')

        amount = bill.total_amount if bill else agreement.rent_amount
        if amount <= 0 or attrs.get('amount', amount) != amount:
            raise serializers.ValidationError('The amount does not match the current statement. Refresh and try again.')

        existing = RentPayment.objects.select_for_update().filter(agreement=agreement, payment_month=month).first()
        if existing:
            if existing.paid_at or existing.esewa_verified:
                raise serializers.ValidationError('This month has already been paid.')
            if existing.amount != amount or existing.bill_id != (bill.pk if bill else None):
                raise serializers.ValidationError('The existing payment differs from this statement. Contact support.')
        self.existing = existing
        attrs.update(agreement=agreement, payment_month=month, bill=bill, amount=amount)
        return attrs

    def create(self, validated_data):
        return self.existing or RentPayment.objects.create(**validated_data)


class EsewaInitiateSerializer(serializers.Serializer):
    payment = serializers.UUIDField()


class EsewaCallbackSerializer(serializers.Serializer):
    data = serializers.CharField(max_length=8192, trim_whitespace=False)
