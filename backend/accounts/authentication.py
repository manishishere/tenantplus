from rest_framework.exceptions import PermissionDenied
from rest_framework_simplejwt.authentication import JWTAuthentication


class VerifiedJWTAuthentication(JWTAuthentication):
    """Restrict unverified sessions to the explicitly allowed account views."""

    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        if not user.is_email_verified:
            raise PermissionDenied('Verify your email to continue.')
        return user
