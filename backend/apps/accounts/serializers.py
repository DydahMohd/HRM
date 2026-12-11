from django.contrib.auth import authenticate, get_user_model, password_validation
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import Membership

User = get_user_model()


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, trim_whitespace=False)
    organization_slug = serializers.SlugField(required=False, allow_blank=False)

    def validate(self, attrs):
        email = attrs["email"].strip().lower()
        user = authenticate(
            request=self.context.get("request"),
            username=email,
            password=attrs["password"],
        )
        if user is None or not user.is_active:
            raise AuthenticationFailed("Invalid email, password, or workspace.")

        memberships = Membership.objects.filter(
            user=user,
            status=Membership.Status.ACTIVE,
            organization__status="active",
        ).select_related("organization").prefetch_related("roles")
        organization_slug = attrs.get("organization_slug")
        if organization_slug:
            membership = memberships.filter(organization__slug=organization_slug).first()
        else:
            matches = list(memberships[:2])
            membership = matches[0] if len(matches) == 1 else None
            if len(matches) > 1:
                raise serializers.ValidationError(
                    {"organization_slug": "Enter your workspace slug to select an organization."}
                )

        if membership is None:
            raise AuthenticationFailed("Invalid email, password, or workspace.")

        refresh = RefreshToken.for_user(user)
        refresh["organization_id"] = str(membership.organization_id)
        return {
            "user": user,
            "membership": membership,
            "access": str(refresh.access_token),
            "refresh": str(refresh),
        }


class CookieRefreshSerializer(TokenRefreshSerializer):
    def validate(self, attrs):
        try:
            refresh = RefreshToken(attrs["refresh"])
        except TokenError as exc:
            raise InvalidToken("The refresh token is invalid or expired.") from exc

        user_id = refresh.get("user_id")
        organization_id = refresh.get("organization_id")
        membership = (
            Membership.objects.filter(
                user_id=user_id,
                organization_id=organization_id,
                status=Membership.Status.ACTIVE,
                organization__status="active",
                user__is_active=True,
            )
            .select_related("user", "organization")
            .prefetch_related("roles")
            .first()
        )
        if membership is None:
            raise InvalidToken("The organization membership is no longer active.")

        data = super().validate(attrs)
        data["user"] = membership.user
        data["membership"] = membership
        return data


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField(max_length=128)
    token = serializers.CharField(max_length=256)
    new_password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate(self, attrs):
        try:
            user_id = force_str(urlsafe_base64_decode(attrs["uid"]))
            user = User._default_manager.get(pk=user_id, is_active=True)
        except (DjangoValidationError, TypeError, ValueError, User.DoesNotExist) as exc:
            raise serializers.ValidationError({"token": "The reset link is invalid or expired."}) from exc

        if not default_token_generator.check_token(user, attrs["token"]):
            raise serializers.ValidationError({"token": "The reset link is invalid or expired."})

        try:
            password_validation.validate_password(attrs["new_password"], user=user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"new_password": exc.messages}) from exc

        attrs["user"] = user
        return attrs
