from decimal import Decimal
from uuid import UUID

from django.db import transaction
from django.db.models import Count, Max, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.permissions import IsAdminUser, IsTenant
from utilities.models import UtilityBill
from core.services.pdf_generator import generate_receipt_pdf
from agreements.models import Agreement

from .esewa import create_checkout
from .settlement import payment_is_current, verify_checkout
from .models import EsewaPaymentLog
from .models import RentPayment
from .pagination import RentPaymentPagination
from .serializers import (
    EsewaCallbackSerializer,
    EsewaInitiateSerializer,
    RentPaymentCreateSerializer,
    RentPaymentDetailSerializer,
    RentPaymentListSerializer,
)


def _parse_agreement_id(value):
    try:
        return UUID(str(value))
    except (TypeError, ValueError):
        return None


def _serializer_detail_error(serializer):
    errors = serializer.errors
    if isinstance(errors, dict):
        for value in errors.values():
            if isinstance(value, list) and value:
                return str(value[0])
            if value:
                return str(value)
    if isinstance(errors, list) and errors:
        return str(errors[0])
    return 'Invalid input.'


class RentPaymentListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, *args, **kwargs):
        if request.user.role == 'tenant':
            queryset = RentPayment.objects.filter(agreement__tenant=request.user, paid_at__isnull=False)
        elif request.user.role == 'landlord':
            queryset = RentPayment.objects.filter(agreement__landlord=request.user, paid_at__isnull=False)
        else:
            queryset = RentPayment.objects.none()

        agreement_id = request.query_params.get('agreement_id')
        if agreement_id:
            parsed_agreement_id = _parse_agreement_id(agreement_id)
            if parsed_agreement_id is None:
                return Response({'detail': 'Invalid agreement_id.'}, status=status.HTTP_400_BAD_REQUEST)
            queryset = queryset.filter(agreement_id=parsed_agreement_id)

        queryset = queryset.select_related('agreement').order_by('-payment_month', '-id')
        paginator = RentPaymentPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        if page is not None:
            serializer = RentPaymentListSerializer(page, many=True)
            return paginator.get_paginated_response(serializer.data)

        serializer = RentPaymentListSerializer(queryset, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        if not IsTenant().has_permission(request, self):
            return Response({'detail': 'Only tenants can record rent payments.'}, status=status.HTTP_403_FORBIDDEN)

        serializer = RentPaymentCreateSerializer(data=request.data, context={'request': request})
        if not serializer.is_valid():
            return Response({'detail': _serializer_detail_error(serializer)}, status=status.HTTP_400_BAD_REQUEST)
        payment = serializer.save()
        return Response(RentPaymentDetailSerializer(payment).data, status=status.HTTP_201_CREATED)


class PaymentHistoryView(APIView):
    permission_classes = [IsAdminUser]

    def get(self, request):
        payments = RentPayment.objects.prefetch_related('esewa_logs').order_by('-created_at', '-id')
        paginator = RentPaymentPagination()
        rows = []
        for payment in paginator.paginate_queryset(payments, request, view=self):
            logs = payment.esewa_logs.all()
            complete = next((log for log in logs if log.status == EsewaPaymentLog.STATUS_COMPLETE), None)
            review = next((log for log in logs if log.status == EsewaPaymentLog.STATUS_REVIEW), None)
            reference = review or complete
            rows.append({
                'id': str(payment.pk), 'receipt_no': payment.receipt_no,
                'payment_month': payment.payment_month, 'amount': str(payment.amount + payment.late_fee),
                'paid_at': payment.paid_at, 'transaction_id': reference.transaction_code if reference else None,
                'status': 'review' if review else ('paid' if payment.paid_at else 'pending'),
            })
        return paginator.get_paginated_response(rows)


class RentPaymentDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, *args, **kwargs):
        payment = get_object_or_404(RentPayment, id=kwargs['id'])
        if request.user != payment.agreement.tenant and request.user != payment.agreement.landlord:
            return Response({'detail': 'You do not have access to this payment record.'}, status=status.HTTP_403_FORBIDDEN)
        serializer = RentPaymentDetailSerializer(payment)
        return Response(serializer.data, status=status.HTTP_200_OK)


class RentPaymentSummaryView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, *args, **kwargs):
        if not IsTenant().has_permission(request, self):
            return Response({'detail': 'Only tenants can view rent payment summaries.'}, status=status.HTTP_403_FORBIDDEN)

        agreement_id = request.query_params.get('agreement_id')
        if not agreement_id:
            return Response({'detail': 'agreement_id query parameter is required.'}, status=status.HTTP_400_BAD_REQUEST)

        parsed_agreement_id = _parse_agreement_id(agreement_id)
        if parsed_agreement_id is None:
            return Response({'detail': 'Invalid agreement_id.'}, status=status.HTTP_400_BAD_REQUEST)

        agreement = get_object_or_404(Agreement, id=parsed_agreement_id)
        if request.user != agreement.tenant:
            return Response({'detail': 'You do not have access to this agreement.'}, status=status.HTTP_403_FORBIDDEN)

        payments = RentPayment.objects.filter(agreement=agreement, paid_at__isnull=False)
        aggregates = payments.aggregate(
            total_paid=Sum('amount'),
            total_late_fees=Sum('late_fee'),
            payments_count=Count('id'),
            last_payment_date=Max('paid_at'),
            last_payment_month=Max('payment_month'),
        )

        return Response(
            {
                'agreement_id': str(agreement.id),
                'rent_amount': agreement.rent_amount,
                'total_paid': aggregates['total_paid'] or Decimal('0.00'),
                'total_late_fees': aggregates['total_late_fees'] or Decimal('0.00'),
                'payments_count': aggregates['payments_count'],
                'last_payment_date': aggregates['last_payment_date'],
                'last_payment_month': aggregates['last_payment_month'],
            },
            status=status.HTTP_200_OK,
        )


class EsewaInitiateView(APIView):
    permission_classes = [IsTenant]

    @transaction.atomic
    def post(self, request):
        serializer = EsewaInitiateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        pending = get_object_or_404(
            RentPayment, pk=serializer.validated_data['payment'], agreement__tenant=request.user,
        )
        agreement = get_object_or_404(Agreement.objects.select_for_update(), pk=pending.agreement_id, tenant=request.user)
        bill = None
        if pending.bill_id:
            bill = UtilityBill.objects.select_for_update().filter(pk=pending.bill_id).first()
        payment = get_object_or_404(RentPayment.objects.select_for_update(), pk=pending.pk, agreement=agreement)
        if not payment_is_current(agreement, payment, bill, advance=False):
            return Response({'detail': 'This payment is no longer due. Refresh your statement.'}, status=400)
        return Response(create_checkout(payment))


class EsewaVerifyView(APIView):
    # The browser returns from eSewa to the authenticated SPA, which sends the
    # signed payload here. A GET must never update a ledger or activate a lease.
    permission_classes = [IsTenant]

    def post(self, request):
        serializer = EsewaCallbackSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(verify_checkout(serializer.validated_data['data'], request.user))


class RentPaymentReceiptDownloadView(APIView):
    """Download the rent payment receipt as a PDF."""

    permission_classes = [IsAuthenticated]

    def get(self, request, *args, **kwargs):
        payment = get_object_or_404(RentPayment, id=kwargs['id'])
        if request.user != payment.agreement.tenant and request.user != payment.agreement.landlord:
            return Response({'detail': 'You do not have access to this payment receipt.'}, status=status.HTTP_403_FORBIDDEN)
        
        if not payment.paid_at or not payment.receipt_no:
            return Response({'detail': 'Payment receipt is only available after payment has been successfully verified.'}, status=status.HTTP_400_BAD_REQUEST)

        pdf_data = generate_receipt_pdf(payment)
        response = HttpResponse(pdf_data, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="Receipt_{payment.receipt_no or payment.id}.pdf"'
        return response


class SendRentReminderView(APIView):
    """Allow landlords/admins to send 1-click rent due reminder emails to tenants."""

    permission_classes = [IsAuthenticated]

    def post(self, request, *args, **kwargs):
        agreement_id = _parse_agreement_id(request.data.get('agreement_id'))
        if not agreement_id:
            return Response({'detail': 'agreement_id is required.'}, status=status.HTTP_400_BAD_REQUEST)
        
        agreement = get_object_or_404(Agreement, id=agreement_id)
        if request.user != agreement.landlord and request.user.role != 'admin':
            return Response({'detail': 'Only the landlord can send reminders for this agreement.'}, status=status.HTTP_403_FORBIDDEN)
        
        from .services import send_rent_due_reminder
        success = send_rent_due_reminder(agreement)
        if success:
            return Response({'detail': f'Rent due reminder email sent to {agreement.tenant.email}.'}, status=status.HTTP_200_OK)
        return Response({'detail': 'Failed to send reminder email.'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class ApplyLateFeeView(APIView):
    """Apply the contractual grace period once to an unpaid rental month."""

    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request, id):
        from django.utils import timezone

        pending = get_object_or_404(RentPayment, pk=id)
        agreement = get_object_or_404(Agreement.objects.select_for_update(), pk=pending.agreement_id)
        if request.user != agreement.landlord:
            return Response({'detail': 'Only the landlord can apply a late fee.'}, status=403)
        payment = get_object_or_404(RentPayment.objects.select_for_update(), pk=id)
        if agreement.status != Agreement.STATUS_ACTIVE or payment.paid_at or payment.esewa_verified:
            return Response({'detail': 'Only unpaid active rent can incur a late fee.'}, status=400)
        if payment.late_fee_applied_by_landlord or payment.esewa_logs.exists():
            return Response({'detail': 'A fee was already applied or checkout has begun.'}, status=400)
        if payment.bill_id and (payment.bill.status == UtilityBill.STATUS_PAID or timezone.localdate() <= payment.bill.due_date):
            return Response({'detail': 'This statement is not overdue.'}, status=400)
        payment.calculate_late_fee()
        if not payment.is_late:
            return Response({'detail': 'The payment grace period has not ended.'}, status=400)
        payment.late_fee_applied_by_landlord = True
        payment.save(update_fields=['late_fee', 'is_late', 'late_fee_applied_by_landlord'])
        return Response(RentPaymentDetailSerializer(payment).data)
