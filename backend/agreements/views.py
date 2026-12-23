from decimal import Decimal

from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Agreement
from .services import expire_advance
from .pagination import AgreementPagination
from .serializers import (
    AgreementSigningSerializer,
    AgreementDetailSerializer,
    AgreementListSerializer,
    AgreementTerminateSerializer,
)
from core.services.pdf_generator import generate_agreement_pdf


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


class AgreementListView(APIView):
    """List agreements visible to the authenticated user."""

    permission_classes = [IsAuthenticated]

    def get(self, request, *args, **kwargs):
        """Return agreements for the current tenant or landlord."""
        if request.user.role == 'tenant':
            queryset = Agreement.objects.filter(tenant=request.user)
        elif request.user.role == 'landlord':
            queryset = Agreement.objects.filter(landlord=request.user)
        else:
            queryset = Agreement.objects.none()

        queryset = queryset.select_related('property', 'tenant', 'landlord', 'renewal_proposed_by')
        paginator = AgreementPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        if page is not None:
            serializer = AgreementListSerializer(page, many=True)
            return paginator.get_paginated_response(serializer.data)

        serializer = AgreementListSerializer(queryset, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class AgreementDetailView(APIView):
    """Return the detail view for a single agreement."""

    permission_classes = [IsAuthenticated]

    def get(self, request, *args, **kwargs):
        """Return a single agreement if the user is related to it."""
        agreement = get_object_or_404(Agreement, id=kwargs['id'])
        if request.user != agreement.tenant and request.user != agreement.landlord:
            return Response({'detail': 'You do not have access to this agreement.'}, status=status.HTTP_403_FORBIDDEN)
        serializer = AgreementDetailSerializer(agreement)
        return Response(serializer.data, status=status.HTTP_200_OK)


class AgreementAcknowledgeView(APIView):
    """Allow a tenant or landlord to acknowledge or reject a signed agreement."""

    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def patch(self, request, *args, **kwargs):
        """Record acknowledgment or rejection from the current tenant or landlord."""
        agreement = get_object_or_404(Agreement.objects.select_for_update(), id=kwargs['id'])
        if request.user != agreement.tenant and request.user != agreement.landlord:
            return Response({'detail': 'You do not have access to this agreement.'}, status=status.HTTP_403_FORBIDDEN)

        if agreement.status not in (Agreement.STATUS_ACTIVE, Agreement.STATUS_PENDING_ADVANCE):
            return Response({'detail': 'This agreement is closed.'}, status=status.HTTP_400_BAD_REQUEST)
        action = request.data.get('action', 'approve')
        if action not in ('approve', 'reject'):
            return Response({'detail': 'Invalid action.'}, status=status.HTTP_400_BAD_REQUEST)
        reason = request.data.get('reason', '')

        if action == 'approve':
            if request.user == agreement.tenant:
                agreement.tenant_acknowledged = True
            elif request.user == agreement.landlord:
                agreement.landlord_acknowledged = True

            # Acknowledgment does not settle the advance payment.
            if agreement.tenant_acknowledged and agreement.landlord_acknowledged:
                agreement.signed_doc_status = 'acknowledged'

        elif action == 'reject':
            # Reset mutual acknowledgments on rejection, require re-upload
            agreement.tenant_acknowledged = False
            agreement.landlord_acknowledged = False
            agreement.signed_doc_status = 'rejected'
            agreement.tenant_signature_url = None
            agreement.landlord_signature_url = None
            agreement.signed_document_url = None
            agreement.rejection_reason = reason or f"Rejected by {request.user.full_name or request.user.email}."

        agreement.save()
        return Response(AgreementDetailSerializer(agreement).data, status=status.HTTP_200_OK)


class AgreementUploadSignedView(APIView):
    """A party may supply their own signature or edit witness details."""

    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def patch(self, request, id):
        agreement = get_object_or_404(Agreement.objects.select_for_update(), pk=id)
        if request.user not in (agreement.tenant, agreement.landlord):
            return Response({'detail': 'You do not have access to this agreement.'}, status=403)
        if agreement.status not in (Agreement.STATUS_ACTIVE, Agreement.STATUS_PENDING_ADVANCE):
            return Response({'detail': 'This agreement is closed.'}, status=400)

        party = 'tenant' if request.user == agreement.tenant else 'landlord'
        other = 'landlord' if party == 'tenant' else 'tenant'
        if f'{other}_signature_url' in request.data:
            return Response({'detail': 'You can only sign for yourself.'}, status=403)
        serializer = AgreementSigningSerializer(agreement, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        changes = dict(serializer.validated_data)
        signature = changes.pop(f'{party}_signature_url', None) or changes.pop('signed_document_url', None)
        changes.pop('signed_document_url', None)
        if signature:
            changes[f'{party}_signature_url'] = signature
            changes[f'{party}_acknowledged'] = True
            changes['rejection_reason'] = ''
            changes['signed_doc_status'] = (
                'acknowledged' if getattr(agreement, f'{other}_acknowledged') else 'uploaded_pending_ack'
            )
        if not changes:
            return Response({'detail': 'Provide a signature or witness details.'}, status=400)
        for name, value in changes.items():
            setattr(agreement, name, value)
        agreement.save(update_fields=[*changes, 'updated_at'])
        return Response(AgreementDetailSerializer(agreement).data)


class AgreementTerminateView(APIView):
    """Allow either party to terminate an active agreement."""

    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def patch(self, request, *args, **kwargs):
        """Terminate an active agreement and make the property available again."""
        agreement = get_object_or_404(Agreement.objects.select_for_update(), id=kwargs['id'])
        if request.user != agreement.tenant and request.user != agreement.landlord:
            return Response({'detail': 'You do not have access to this agreement.'}, status=status.HTTP_403_FORBIDDEN)
        if agreement.status != Agreement.STATUS_ACTIVE:
            return Response({'detail': 'This agreement is not active.'}, status=status.HTTP_400_BAD_REQUEST)

        serializer = AgreementTerminateSerializer(data=request.data)
        if not serializer.is_valid():
            return Response({'detail': _serializer_detail_error(serializer)}, status=status.HTTP_400_BAD_REQUEST)

        agreement.status = Agreement.STATUS_TERMINATED
        agreement.save(update_fields=['status', 'updated_at'])
        from properties.models import Property
        listing = Property.objects.select_for_update().get(pk=agreement.property_id)
        if listing.verification_status == 'verified' and not listing.agreements.filter(
            status__in=[Agreement.STATUS_ACTIVE, Agreement.STATUS_PENDING_ADVANCE],
        ).exists():
            listing.is_available = True
            listing.save(update_fields=['is_available', 'updated_at'])

        return Response(AgreementDetailSerializer(agreement).data, status=status.HTTP_200_OK)


class AgreementPDFDownloadView(APIView):
    """Download the tenancy agreement as a PDF with clean, descriptive filename."""

    permission_classes = [IsAuthenticated]

    def get(self, request, *args, **kwargs):
        agreement = get_object_or_404(Agreement, id=kwargs['id'])
        if request.user != agreement.tenant and request.user != agreement.landlord and request.user.role != 'admin':
            return Response({'detail': 'You do not have access to this agreement.'}, status=status.HTTP_403_FORBIDDEN)
        
        pdf_bytes = generate_agreement_pdf(agreement)
        tenant_name = (agreement.tenant.full_name or agreement.tenant.email).replace(' ', '_')
        prop_title = agreement.property.title.replace(' ', '_')
        filename = f"House_Rent_Agreement_{tenant_name}_{prop_title}.pdf"
        
        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response


class AgreementPayAdvanceView(APIView):
    """Create a checkout only while this tenant's reservation is valid."""

    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request, id):
        from rent_payments.esewa import create_checkout, require_gateway
        from rent_payments.models import RentPayment
        from rent_payments.settlement import payment_is_current

        agreement = get_object_or_404(Agreement.objects.select_for_update(), pk=id)
        if request.user != agreement.tenant:
            return Response({'detail': 'Only the tenant can pay the advance.'}, status=403)
        if agreement.status != Agreement.STATUS_PENDING_ADVANCE:
            return Response({'detail': 'This agreement does not require an advance payment.'}, status=400)
        if expire_advance(agreement):
            return Response({'detail': 'The advance payment window expired. The reservation was cancelled.'}, status=400)
        require_gateway()
        payment, _ = RentPayment.objects.select_for_update().get_or_create(
            agreement=agreement, payment_month=agreement.start_date.replace(day=1),
            defaults={'amount': agreement.advance_amount or agreement.rent_amount, 'notes': 'Advance rent'},
        )
        if not payment_is_current(agreement, payment, None, advance=True):
            raise serializers.ValidationError({'detail': 'The advance cannot be paid. Please contact support.'})
        return Response(create_checkout(payment, advance=True))


class AgreementProposeRenewalView(APIView):
    """Propose a 1-year agreement renewal with optional 1-10% rent escalation slider."""

    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        agreement = get_object_or_404(Agreement.objects.select_for_update(), id=kwargs['id'])
        if request.user != agreement.tenant and request.user != agreement.landlord:
            return Response({'detail': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
        if agreement.status != Agreement.STATUS_ACTIVE:
            return Response({'detail': 'Only an active agreement can be renewed.'}, status=400)

        if agreement.renewal_status == 'proposed':
            return Response({'detail': 'A renewal proposal is already pending.'}, status=409)
        increase_percent = serializers.DecimalField(
            max_digits=5, decimal_places=2, min_value=0, max_value=10,
        ).run_validation(request.data.get('increase_percent', 0))
        proposed_rent = (agreement.rent_amount * (1 + increase_percent / 100)).quantize(Decimal('0.01'))
        if proposed_rent >= Decimal('100000000'):
            return Response({'detail': 'The proposed rent is too high.'}, status=400)

        agreement.renewal_status = 'proposed'
        agreement.renewal_proposed_by = request.user
        agreement.renewal_proposed_rent = proposed_rent
        agreement.renewal_increase_percent = increase_percent
        agreement.save()

        return Response(AgreementDetailSerializer(agreement).data, status=status.HTTP_200_OK)


class AgreementRespondRenewalView(APIView):
    """Accept or reject a proposed agreement renewal."""

    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        agreement = get_object_or_404(Agreement.objects.select_for_update(), id=kwargs['id'])
        if request.user != agreement.tenant and request.user != agreement.landlord:
            return Response({'detail': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)
        if agreement.status != Agreement.STATUS_ACTIVE:
            return Response({'detail': 'Only an active agreement can be renewed.'}, status=400)

        if agreement.renewal_status != 'proposed':
            return Response({'detail': 'No pending renewal proposal for this agreement.'}, status=status.HTTP_400_BAD_REQUEST)

        if agreement.renewal_proposed_by == request.user:
            return Response({'detail': 'You cannot accept/reject your own renewal proposal.'}, status=status.HTTP_400_BAD_REQUEST)

        action = request.data.get('action')
        if action == 'accept':
            from dateutil.relativedelta import relativedelta
            agreement.renewal_status = 'accepted'
            agreement.end_date = agreement.end_date + relativedelta(years=1)
            if agreement.renewal_proposed_rent:
                agreement.rent_amount = agreement.renewal_proposed_rent
            agreement.save()
        elif action == 'reject':
            agreement.renewal_status = 'rejected'
            agreement.save()
        else:
            return Response({'detail': 'Invalid action. Choose accept or reject.'}, status=status.HTTP_400_BAD_REQUEST)

        return Response(AgreementDetailSerializer(agreement).data, status=status.HTTP_200_OK)


class AgreementAdminListView(APIView):
    """Return all agreements for administrative oversight."""

    permission_classes = [IsAuthenticated]

    def get(self, request, *args, **kwargs):
        from core.permissions import IsAdminUser
        if not IsAdminUser().has_permission(request, self):
            return Response({'detail': 'Admin access required.'}, status=status.HTTP_403_FORBIDDEN)

        agreements = Agreement.objects.select_related('tenant', 'landlord', 'property', 'renewal_proposed_by').order_by('-created_at')
        serializer = AgreementListSerializer(agreements, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)
