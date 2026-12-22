from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.permissions import IsTenant
from core.photos import photo_response

from .models import MaintenanceImage, MaintenanceRequest
from .pagination import MaintenancePagination
from .serializers import (
    MaintenanceRequestCreateSerializer,
    MaintenanceRequestDetailSerializer,
    MaintenanceRequestListSerializer,
    MaintenanceRequestUpdateSerializer,
    MaintenanceStatusUpdateSerializer,
)


def visible_tickets(user):
    tickets = MaintenanceRequest.objects.select_related('property')
    if user.role == 'tenant':
        return tickets.filter(tenant=user)
    if user.role == 'landlord':
        return tickets.filter(property__landlord=user)
    if user.role == 'admin':
        return tickets
    return tickets.none()


class MaintenanceListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        tickets = visible_tickets(request.user)
        status_filter = request.query_params.get('status')
        if status_filter:
            tickets = tickets.filter(status=status_filter)
        paginator = MaintenancePagination()
        page = paginator.paginate_queryset(tickets, request, view=self)
        return paginator.get_paginated_response(MaintenanceRequestListSerializer(page, many=True).data)

    def post(self, request):
        if not IsTenant().has_permission(request, self):
            return Response({'detail': 'Only tenants can log maintenance requests.'}, status=status.HTTP_403_FORBIDDEN)

        serializer = MaintenanceRequestCreateSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        ticket = serializer.save(tenant=request.user)
        return Response(MaintenanceRequestDetailSerializer(ticket).data, status=status.HTTP_201_CREATED)


class MaintenanceDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, id):
        ticket = get_object_or_404(visible_tickets(request.user), pk=id)
        return Response(MaintenanceRequestDetailSerializer(ticket).data)

    @transaction.atomic
    def patch(self, request, id):
        ticket = get_object_or_404(visible_tickets(request.user).select_for_update(), pk=id)
        if request.user == ticket.property.landlord:
            serializer = MaintenanceStatusUpdateSerializer(data=request.data)
        elif request.user == ticket.tenant:
            if ticket.status != MaintenanceRequest.STATUS_PENDING:
                return Response({'detail': 'A ticket under review or closed can no longer be edited.'},
                                status=status.HTTP_400_BAD_REQUEST)
            serializer = MaintenanceRequestUpdateSerializer(data=request.data)
        else:
            return Response({'detail': 'Only the tenant or the property owner can update a ticket.'},
                            status=status.HTTP_403_FORBIDDEN)

        serializer.is_valid(raise_exception=True)
        for key, value in serializer.validated_data.items():
            setattr(ticket, key, value)
        ticket.save()
        return Response(MaintenanceRequestDetailSerializer(ticket).data)


class MaintenanceImageView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, id):
        photo = get_object_or_404(MaintenanceImage, pk=id, request__in=visible_tickets(request.user))
        return photo_response(photo.image)
