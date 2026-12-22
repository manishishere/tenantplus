from rest_framework import serializers

from .models import Property, PropertyPhoto, SavedProperty


class PropertyPhotoSerializer(serializers.ModelSerializer):
    """Serialize property photos for read and write operations."""

    class Meta:
        model = PropertyPhoto
        fields = ('id', 'property', 'photo_url', 'sort_order', 'created_at')
        read_only_fields = ('property',)


class PropertyListSerializer(serializers.ModelSerializer):
    """Read-only serializer for listing property summaries."""

    photo_count = serializers.SerializerMethodField()
    landlord_name = serializers.SerializerMethodField()
    landlord_is_verified = serializers.SerializerMethodField()
    first_photo = serializers.SerializerMethodField()
    fuzzy_address = serializers.ReadOnlyField()

    class Meta:
        model = Property
        fields = (
            'id',
            'landlord',
            'title',
            'province',
            'district',
            'municipality',
            'ward_no',
            'tole',
            'fuzzy_address',
            'room_type',
            'furnishing_status',
            'rent_amount',
            'is_available',
            'verification_status',
            'created_at',
            'photo_count',
            'landlord_name',
            'landlord_is_verified',
            'first_photo',
        )

    def get_photo_count(self, obj):
        return obj.photos.count()

    def get_landlord_name(self, obj):
        return obj.landlord.full_name

    def get_landlord_is_verified(self, obj):
        return obj.landlord.is_verified

    def get_first_photo(self, obj):
        photo = obj.photos.first()
        return photo.photo_url if photo else None


class PropertyDetailSerializer(serializers.ModelSerializer):
    """Read-only serializer for full property detail responses."""

    photos = PropertyPhotoSerializer(many=True, read_only=True)
    landlord_name = serializers.SerializerMethodField()
    landlord_email = serializers.ReadOnlyField(source='landlord.email')
    landlord_phone = serializers.ReadOnlyField(source='landlord.phone')
    landlord_is_verified = serializers.SerializerMethodField()
    photo_count = serializers.SerializerMethodField()

    # Privacy-controlled address fields
    display_address = serializers.ReadOnlyField(source="fuzzy_address")
    address_is_full = serializers.BooleanField(read_only=True, default=False)
    fuzzy_address = serializers.ReadOnlyField()

    class Meta:
        model = Property
        fields = (
            'id',
            'landlord',
            'title',
            'description',
            'province',
            'district',
            'municipality',
            'ward_no',
            'tole',
            'landmark',
            'fuzzy_address',
            'display_address',
            'address_is_full',
            'room_type',
            'furnishing_status',
            'rent_amount',
            'is_available',
            'verification_status',
            'rejection_reason',
            'lalpurja_doc_url',
            'electricity_bill_url',
            'created_at',
            'updated_at',
            'photos',
            'landlord_name',
            'landlord_email',
            'landlord_phone',
            'landlord_is_verified',
            'photo_count',
        )

    def to_representation(self, obj):
        data = super().to_representation(obj)
        user = getattr(self.context.get('request'), 'user', None)
        authenticated = user and user.is_authenticated
        if authenticated and (user == obj.landlord or user.role == 'admin'):
            data.update(display_address=obj.full_address, address_is_full=True)
            return data

        # Strip the source fields as well as the formatted address.
        for field in ('lalpurja_doc_url', 'electricity_bill_url', 'rejection_reason'):
            data.pop(field, None)
        active = authenticated and obj.agreements.filter(tenant=user, status='active').exists()
        if active:
            data.update(display_address=obj.full_address, address_is_full=True)
        else:
            data.pop('landmark', None)
            if not (authenticated and obj.applications.filter(tenant=user, status__in=['pending', 'accepted']).exists()):
                data['landlord_email'] = None
                data['landlord_phone'] = None
        return data

    def get_landlord_name(self, obj):
        return obj.landlord.full_name

    def get_landlord_is_verified(self, obj):
        return obj.landlord.is_verified

    def get_photo_count(self, obj):
        return obj.photos.count()


class PropertyCreateUpdateSerializer(serializers.ModelSerializer):
    """Writable serializer for creating and updating property listings."""

    landlord = serializers.PrimaryKeyRelatedField(read_only=True)
    is_available = serializers.BooleanField(read_only=True)

    province = serializers.CharField(required=False, allow_blank=True, default='')
    district = serializers.CharField(required=True)
    municipality = serializers.CharField(required=False, allow_blank=True, default='')
    ward_no = serializers.CharField(required=False, allow_blank=True, default='')
    tole = serializers.CharField(required=False, allow_blank=True, default='')
    landmark = serializers.CharField(required=False, allow_blank=True, default='')
    address = serializers.CharField(required=False, allow_blank=True, default='')
    lalpurja_doc_url = serializers.CharField(required=False, allow_null=True, allow_blank=True)
    electricity_bill_url = serializers.CharField(required=False, allow_null=True, allow_blank=True)
    verification_status = serializers.CharField(read_only=True)

    class Meta:
        model = Property
        fields = (
            'title',
            'description',
            'province',
            'district',
            'municipality',
            'ward_no',
            'tole',
            'landmark',
            'address',
            'room_type',
            'furnishing_status',
            'rent_amount',
            'lalpurja_doc_url',
            'electricity_bill_url',
            'verification_status',
            'landlord',
            'is_available',
        )

    def validate_rent_amount(self, value):
        if value <= 0:
            raise serializers.ValidationError('Rent amount must be greater than zero.')
        return value

    def validate_title(self, value):
        if len(value.strip()) < 5:
            raise serializers.ValidationError('Title must be at least 5 characters long.')
        return value

    def validate(self, attrs):
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if user and not user.is_verified:
            raise serializers.ValidationError('KYC Verification Required: You must complete identity verification under Settings before creating property listings.')
        return attrs

    def create(self, validated_data):
        if not validated_data.get('address'):
            parts = []
            if validated_data.get('landmark'):
                parts.append(validated_data['landmark'])
            if validated_data.get('tole'):
                parts.append(validated_data['tole'])
            if validated_data.get('ward_no'):
                parts.append(f"Ward {validated_data['ward_no']}")
            if validated_data.get('municipality'):
                parts.append(validated_data['municipality'])
            if validated_data.get('district'):
                parts.append(validated_data['district'])
            if validated_data.get('province'):
                parts.append(validated_data['province'])
            validated_data['address'] = ', '.join(parts)
        return super().create(validated_data)



class SavedPropertySerializer(serializers.ModelSerializer):
    """Serialize saved-property relationships for tenants."""

    property = PropertyListSerializer(read_only=True)
    tenant = serializers.PrimaryKeyRelatedField(read_only=True)

    class Meta:
        model = SavedProperty
        fields = ('id', 'property', 'tenant', 'created_at')
