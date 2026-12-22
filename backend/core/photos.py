"""Shared validation and private delivery for photos attached to a tenancy."""
from uuid import uuid4

from django.http import FileResponse, Http404
from PIL import Image
from rest_framework import serializers


PHOTO_TYPES = {'JPEG': 'jpg', 'PNG': 'png', 'WEBP': 'webp'}


class PhotoField(serializers.ImageField):
    def to_internal_value(self, data):
        if getattr(data, 'size', 0) > 5 * 1024 * 1024:
            raise serializers.ValidationError('Each photo must be 5 MB or smaller.')
        photo = super().to_internal_value(data)
        extension = PHOTO_TYPES.get(photo.image.format)
        if not extension:
            raise serializers.ValidationError('Choose a JPEG, PNG or WebP photo.')
        photo.name = f'{uuid4().hex}.{extension}'
        return photo


def photo_response(field):
    """Serve only a recognized image, including for uploads made before validation."""
    if not field:
        raise Http404
    try:
        stream = field.open('rb')
    except FileNotFoundError as exc:
        raise Http404 from exc
    try:
        with Image.open(stream, formats=list(PHOTO_TYPES)) as photo:
            content_type = Image.MIME[photo.format]
        stream.seek(0)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        stream.close()
        raise Http404 from exc
    response = FileResponse(stream, content_type=content_type)
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    return response
