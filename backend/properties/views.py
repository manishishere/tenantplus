from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from rest_framework.decorators import api_view, permission_classes
from core.permissions import IsAdminUser, IsLandlord, IsTenant
from .filters import PropertyFilter
from .models import Property, PropertyPhoto, SavedProperty
from .pagination import PropertyPagination
from .permissions import IsPropertyOwner
from .serializers import (
    PropertyCreateUpdateSerializer,
    PropertyDetailSerializer,
    PropertyListSerializer,
    PropertyPhotoSerializer,
    SavedPropertySerializer,
)


def public_listings():
    return Property.objects.filter(is_available=True, verification_status='verified', landlord__is_active=True)


def visible_listings(user):
    listings = Property.objects.select_related('landlord').prefetch_related('photos')
    if user.is_authenticated and user.role == 'admin':
        return listings
    visible = Q(pk__in=public_listings().values('pk'))
    if user.is_authenticated:
        visible |= Q(landlord=user) | Q(agreements__tenant=user) | Q(applications__tenant=user)
    return listings.filter(visible).distinct()


def reserved(listing):
    return listing.agreements.filter(status__in=['active', 'pending_advance']).exists()


class PropertyListCreateView(APIView):
    """List available properties publicly and allow landlords to create listings."""

    permission_classes = [AllowAny]
    pagination_class = PropertyPagination
    search_fields = ['title', 'description', 'district']
    ordering_fields = ['rent_amount', 'created_at']

    def get(self, request, *args, **kwargs):
        """Return available properties filtered, searched, ordered, and paginated."""
        queryset = public_listings().select_related('landlord').prefetch_related('photos')
        queryset = PropertyFilter(request.GET, queryset=queryset).qs

        search_query = request.query_params.get('search', '').strip()
        if search_query:
            queryset = queryset.filter(
                Q(title__icontains=search_query)
                | Q(description__icontains=search_query)
                | Q(district__icontains=search_query)
                | Q(tole__icontains=search_query)
                | Q(municipality__icontains=search_query)
            )

        ordering = request.query_params.get('ordering', '-created_at')
        if ordering in self.ordering_fields:
            queryset = queryset.order_by(ordering)
        elif ordering in [f'-{field}' for field in self.ordering_fields]:
            queryset = queryset.order_by(ordering)
        else:
            queryset = queryset.order_by('-created_at')

        # Paginate the queryset
        paginator = self.pagination_class()
        page = paginator.paginate_queryset(queryset, request, view=self)
        if page is not None:
            serializer = PropertyListSerializer(page, many=True)
            return paginator.get_paginated_response(serializer.data)
        
        serializer = PropertyListSerializer(queryset, many=True)
        return Response(serializer.data)

    def post(self, request, *args, **kwargs):
        """Create a new property listing for the authenticated landlord."""
        if not IsLandlord().has_permission(request, self):
            return Response({'detail': 'Only landlords can create properties.'}, status=status.HTTP_403_FORBIDDEN)
        if not request.user.is_verified:
            return Response({'detail': 'Verification Required: You must complete citizenship/identity KYC verification under Settings before creating property listings.'}, status=status.HTTP_403_FORBIDDEN)
        serializer = PropertyCreateUpdateSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        property_obj = serializer.save(landlord=request.user)
        return Response(PropertyDetailSerializer(property_obj, context={'request': request}).data, status=status.HTTP_201_CREATED)


class PropertyDetailView(APIView):
    """Retrieve, update, or delete a single property listing."""

    permission_classes = [AllowAny]

    def get(self, request, *args, **kwargs):
        """Return the detail view for a property."""
        property_obj = get_object_or_404(visible_listings(request.user), id=kwargs['id'])
        return Response(PropertyDetailSerializer(property_obj, context={'request': request}).data, status=status.HTTP_200_OK)

    def put(self, request, *args, **kwargs):
        """Allow the owning landlord to update a property listing before verification."""
        # This view combines landlord access with object-level ownership checks.
        if not IsLandlord().has_permission(request, self):
            return Response({'detail': 'Only landlords can update properties.'}, status=status.HTTP_403_FORBIDDEN)
        property_obj = get_object_or_404(Property, id=kwargs['id'])
        if not IsPropertyOwner().has_object_permission(request, self, property_obj):
            return Response({'detail': 'You do not own this property.'}, status=status.HTTP_403_FORBIDDEN)

        if property_obj.verification_status == 'verified' and request.user.role != 'admin':
            return Response({'detail': 'Verified listings are locked against editing to preserve identity and document verification integrity. You may delete this listing if you wish to re-submit.'}, status=status.HTTP_403_FORBIDDEN)

        serializer = PropertyCreateUpdateSerializer(property_obj, data=request.data, partial=False, context={'request': request})
        serializer.is_valid(raise_exception=True)
        serializer.save(verification_status='pending', rejection_reason='')
        return Response(PropertyDetailSerializer(property_obj, context={'request': request}).data, status=status.HTTP_200_OK)

    def patch(self, request, *args, **kwargs):
        """Allow partial updates to property listings before verification."""
        if not IsLandlord().has_permission(request, self):
            return Response({'detail': 'Only landlords can update properties.'}, status=status.HTTP_403_FORBIDDEN)
        property_obj = get_object_or_404(Property, id=kwargs['id'])
        if not IsPropertyOwner().has_object_permission(request, self, property_obj):
            return Response({'detail': 'You do not own this property.'}, status=status.HTTP_403_FORBIDDEN)

        if property_obj.verification_status == 'verified' and request.user.role != 'admin':
            return Response({'detail': 'Verified listings are locked against editing to preserve identity and document verification integrity. You may delete this listing if you wish to re-submit.'}, status=status.HTTP_403_FORBIDDEN)

        serializer = PropertyCreateUpdateSerializer(property_obj, data=request.data, partial=True, context={'request': request})
        serializer.is_valid(raise_exception=True)
        serializer.save(verification_status='pending', rejection_reason='')
        return Response(PropertyDetailSerializer(property_obj, context={'request': request}).data, status=status.HTTP_200_OK)

    def delete(self, request, *args, **kwargs):
        """Delete a property if it has no active agreement and the user owns it (or is admin)."""
        if not request.user or not request.user.is_authenticated:
            return Response({'detail': 'Authentication required.'}, status=status.HTTP_401_UNAUTHORIZED)
            
        property_obj = get_object_or_404(Property, id=kwargs['id'])
        
        # Check permissions: must be property owner or admin
        if request.user.role != 'admin' and property_obj.landlord != request.user:
            return Response({'detail': 'You do not have permission to delete this property listing.'}, status=status.HTTP_403_FORBIDDEN)
            
        # Deleting a property would cascade to agreements and past receipts.
        if property_obj.agreements.exists():
            return Response({'detail': 'Cannot delete a property with an agreement history. Mark it unavailable instead.'}, status=status.HTTP_400_BAD_REQUEST)

        property_obj.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MyListingsView(APIView):
    """Return all listings owned by the current landlord."""

    permission_classes = [IsLandlord]

    def get(self, request, *args, **kwargs):
        """Return every property belonging to the authenticated landlord."""
        # This endpoint is landlord-only and includes all listings regardless of availability.
        listings = Property.objects.filter(landlord=request.user).select_related('landlord').prefetch_related('photos').order_by('-created_at')
        serializer = PropertyListSerializer(listings, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class ToggleAvailabilityView(APIView):
    """Toggle the availability flag for a property listing."""

    permission_classes = [IsLandlord]

    @transaction.atomic
    def patch(self, request, *args, **kwargs):
        """Flip the availability state and respond with the updated value."""
        property_obj = get_object_or_404(Property.objects.select_for_update(), id=kwargs['id'])
        if not IsPropertyOwner().has_object_permission(request, self, property_obj):
            return Response({'detail': 'You do not own this property.'}, status=status.HTTP_403_FORBIDDEN)
        if not property_obj.is_available and (property_obj.verification_status != 'verified' or reserved(property_obj)):
            return Response({'detail': 'Only verified, unoccupied listings can be made available.'}, status=400)
        property_obj.is_available = not property_obj.is_available
        property_obj.save()
        detail = 'Property marked as available.' if property_obj.is_available else 'Property marked as unavailable.'
        return Response(
            {
                'id': str(property_obj.id),
                'is_available': property_obj.is_available,
                'detail': detail,
            },
            status=status.HTTP_200_OK,
        )


class PropertyPhotoListCreateView(APIView):
    """List or create photos for a specific property."""

    permission_classes = [AllowAny]

    def get(self, request, *args, **kwargs):
        """Return all photos for the property ordered by sort order."""
        property_obj = get_object_or_404(visible_listings(request.user), id=kwargs['id'])
        photos = property_obj.photos.all().order_by('sort_order')
        serializer = PropertyPhotoSerializer(photos, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request, *args, **kwargs):
        """Allow an owner landlord to attach a photo to a property."""
        # Photo uploads are owner-only and therefore restricted to landlords.
        if not IsLandlord().has_permission(request, self):
            return Response({'detail': 'Only landlords can upload property photos.'}, status=status.HTTP_403_FORBIDDEN)
        property_obj = get_object_or_404(Property, id=kwargs['id'])
        if not IsPropertyOwner().has_object_permission(request, self, property_obj):
            return Response({'detail': 'You do not own this property.'}, status=status.HTTP_403_FORBIDDEN)
        serializer = PropertyPhotoSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(property=property_obj)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class PropertyPhotoDeleteView(APIView):
    """Delete a photo from a property listing."""

    permission_classes = [IsLandlord]

    def delete(self, request, *args, **kwargs):
        """Delete a property photo if it belongs to the current property's owner."""
        # Photo deletion requires landlord ownership of the parent property.
        property_obj = get_object_or_404(Property, id=kwargs['id'])
        if not IsPropertyOwner().has_object_permission(request, self, property_obj):
            return Response({'detail': 'You do not own this property.'}, status=status.HTTP_403_FORBIDDEN)
        photo = get_object_or_404(PropertyPhoto, id=kwargs['photo_id'], property=property_obj)
        photo.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class SavedPropertyListView(APIView):
    """Return the properties saved by the current tenant."""

    permission_classes = [IsTenant]

    def get(self, request, *args, **kwargs):
        """Return all saved properties for the authenticated tenant."""
        # This endpoint is tenant-only and shows only the current tenant's saved listings.
        saved_properties = SavedProperty.objects.filter(
            tenant=request.user, property__in=public_listings(),
        ).select_related('property__landlord').prefetch_related('property__photos').order_by('-created_at')
        serializer = SavedPropertySerializer(saved_properties, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class SavedPropertyToggleView(APIView):
    """Toggle whether a property is saved for the current tenant."""

    permission_classes = [IsTenant]

    def post(self, request, *args, **kwargs):
        """Create or remove a saved-property relationship as a toggle."""
        # Tenants can save or unsave a property; landlords cannot use this endpoint.
        property_obj = get_object_or_404(public_listings(), id=kwargs['id'])
        saved_property, created = SavedProperty.objects.get_or_create(tenant=request.user, property=property_obj)
        if created:
            return Response({'saved': True, 'detail': 'Property saved.'}, status=status.HTTP_201_CREATED)
        saved_property.delete()
        return Response({'saved': False, 'detail': 'Property removed from saved.'}, status=status.HTTP_200_OK)



@api_view(['GET'])
@permission_classes([IsAdminUser])
def admin_property_list(request):
    """Return all property listings with full documents for admin moderation."""
    properties = Property.objects.select_related('landlord').prefetch_related('photos').order_by('-created_at')
    serializer = PropertyDetailSerializer(properties, many=True, context={'request': request})
    return Response(serializer.data, status=status.HTTP_200_OK)


@api_view(['POST'])
@permission_classes([IsAdminUser])
@transaction.atomic
def admin_moderate_property(request, id):
    """Verify or delist property listing status as an administrator with optional reason."""
    property_obj = get_object_or_404(Property.objects.select_for_update(), id=id)
    action = request.data.get('action')
    reason = request.data.get('reason', '').strip()
    is_available = request.data.get('is_available')

    if action == 'verify':
        property_obj.verification_status = 'verified'
        property_obj.is_available = not reserved(property_obj)
        property_obj.rejection_reason = ''
        property_obj.save()
        msg = f'Property listing "{property_obj.title}" verified successfully!'
    elif action == 'unverify':
        property_obj.verification_status = 'pending'
        property_obj.save()
        msg = f'Property listing "{property_obj.title}" reset to pending verification.'
    elif action in ['delist', 'flag', 'reject']:
        property_obj.verification_status = 'flagged'
        property_obj.is_available = False
        property_obj.rejection_reason = reason or 'Listing removed following credential & document audit.'
        property_obj.save()
        msg = f'Property listing "{property_obj.title}" delisted.'
    elif is_available is not None:
        if not isinstance(is_available, bool) or (is_available and (
            property_obj.verification_status != 'verified' or reserved(property_obj)
        )):
            return Response({'detail': 'Invalid availability for this property.'}, status=400)
        property_obj.is_available = is_available
        property_obj.save(update_fields=['is_available'])
        msg = f'Property listing "{property_obj.title}" availability updated.'
    else:
        msg = 'No action taken.'

    return Response({
        'detail': msg,
        'property': PropertyDetailSerializer(property_obj, context={'request': request}).data
    }, status=status.HTTP_200_OK)

