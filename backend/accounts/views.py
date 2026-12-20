
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.db import transaction
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode

from rest_framework import status, serializers
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import RefreshToken
from .serializers import (
    AccountActivationSerializer,
    ActivationResendSerializer,
    CurrentUserSerializer,
)
from memberships.models import MembershipApplication
from .services import send_account_activation_email
from .throttles import (
    ActivationResendEmailThrottle,
    ActivationResendIPThrottle,
)

class CurrentUserView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        serializer = CurrentUserSerializer(request.user)
        return Response(serializer.data)


class ActivateAccountView(APIView):
    permission_classes = [AllowAny]

    @transaction.atomic
    def post(self, request):
        serializer = AccountActivationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        uid = serializer.validated_data["uid"]
        token = serializer.validated_data["token"]
        password = serializer.validated_data["password"]

        User = get_user_model()

        try:
            user_id = force_str(urlsafe_base64_decode(uid))
            user = User.objects.select_for_update().get(pk=user_id)
        except (TypeError, ValueError, OverflowError, User.DoesNotExist):
            return Response(
                {"detail": "Invalid or expired activation link."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if user.is_active or not default_token_generator.check_token(
            user, token
        ):
            return Response(
                {"detail": "Invalid or expired activation link."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user.set_password(password)
        user.is_active = True
        user.save(update_fields=["password", "is_active"])

        return Response(
            {"detail": "Your account has been activated successfully."},
            status=status.HTTP_200_OK,
        )
class ResendActivationEmailView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [
        ActivationResendIPThrottle,
        ActivationResendEmailThrottle,
    ]

    def post(self, request):
        serializer = ActivationResendSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        email = serializer.validated_data["email"]

        User = get_user_model()

        user = User.objects.filter(
            email__iexact=email,
            is_active=False,
        ).first()

        if user and MembershipApplication.objects.filter(
            user=user,
            status=MembershipApplication.Status.APPROVED,
        ).exists():
            send_account_activation_email(user)

        return Response(
            {
                "detail": (
                    "If an eligible inactive account exists for that email, "
                    "an activation link will be sent."
                )
            },
            status=status.HTTP_200_OK,
        )

class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField(write_only=True)


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            refresh = RefreshToken(
                serializer.validated_data["refresh"]
            )

            token_user_id = refresh[api_settings.USER_ID_CLAIM]

            if str(token_user_id) != str(request.user.pk):
                return Response(
                    {"detail": "Invalid refresh token."},
                    status=status.HTTP_403_FORBIDDEN,
                )

            refresh.blacklist()

        except (TokenError, KeyError):
            return Response(
                {"detail": "Invalid or expired refresh token."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {"detail": "Successfully logged out."},
            status=status.HTTP_205_RESET_CONTENT,
        )