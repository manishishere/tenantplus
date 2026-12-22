from rest_framework import generics, permissions, status
from rest_framework.response import Response
from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework.serializers import UUIDField
from .models import Conversation
from .serializers import ConversationSerializer, ChatMessageSerializer
from accounts.models import User
from properties.models import Property


class ConversationListCreateView(generics.ListCreateAPIView):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = ConversationSerializer

    def get_queryset(self):
        user = self.request.user
        return Conversation.objects.filter(
            Q(landlord=user) | Q(tenant=user)
        ).select_related('landlord', 'tenant', 'property')

    def create(self, request, *args, **kwargs):
        other_user_id = request.data.get('other_user_id')
        property_id = request.data.get('property_id')

        if not other_user_id:
            return Response({'detail': 'other_user_id is required'}, status=status.HTTP_400_BAD_REQUEST)

        other_user = get_object_or_404(User, pk=UUIDField().run_validation(other_user_id), is_active=True)
        prop_obj = None
        if property_id:
            prop_obj = get_object_or_404(Property, pk=UUIDField().run_validation(property_id))

        if request.user == other_user:
            return Response({'detail': 'Cannot chat with yourself'}, status=status.HTTP_400_BAD_REQUEST)

        # Determine Landlord and Tenant
        if request.user.role == 'landlord':
            landlord = request.user
            tenant = other_user
        elif other_user.role == 'landlord':
            landlord = other_user
            tenant = request.user
        else:
            landlord = request.user
            tenant = other_user

        # Restrict Chat Creation: Must have an accepted application or active agreement
        if request.user.role != 'admin' and other_user.role != 'admin':
            from applications.models import Application
            from agreements.models import Agreement
            property_filter = {'property': prop_obj} if prop_obj else {}
            has_accepted_app = Application.objects.filter(
                **property_filter,
                tenant=tenant,
                property__landlord=landlord,
                status=Application.STATUS_ACCEPTED
            ).exists()
            has_active_agreement = Agreement.objects.filter(
                **property_filter,
                tenant=tenant,
                landlord=landlord,
                status=Agreement.STATUS_ACTIVE
            ).exists()
            if not has_accepted_app and not has_active_agreement:
                return Response(
                    {'detail': 'Direct chat can only be initiated after a rental application has been accepted or an active agreement exists.'},
                    status=status.HTTP_403_FORBIDDEN
                )

        conversation, created = Conversation.objects.get_or_create(
            landlord=landlord, tenant=tenant, property=prop_obj,
        )
        serializer = self.get_serializer(conversation, context={'request': request})
        return Response(serializer.data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class ChatMessageListCreateView(generics.ListCreateAPIView):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = ChatMessageSerializer

    def get_conversation(self):
        user = self.request.user
        return get_object_or_404(
            Conversation.objects.filter(Q(landlord=user) | Q(tenant=user)),
            pk=self.kwargs['conversation_id'],
        )

    def get_queryset(self):
        return self.get_conversation().messages.select_related('sender', 'recipient')

    def list(self, request, *args, **kwargs):
        messages = self.get_queryset()
        messages.filter(recipient=request.user, is_read=False).update(is_read=True)
        return Response(self.get_serializer(messages, many=True).data)

    def perform_create(self, serializer):
        conversation = self.get_conversation()
        recipient = conversation.tenant if self.request.user == conversation.landlord else conversation.landlord
        serializer.save(conversation=conversation, sender=self.request.user, recipient=recipient)
        conversation.save(update_fields=['updated_at'])
