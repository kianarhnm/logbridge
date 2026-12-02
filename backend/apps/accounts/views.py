"""API views for LogBridge authentication, session lifecycle, verification, and password reset."""

from __future__ import annotations

from django.conf import settings
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from drf_spectacular.utils import OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.exceptions import AuthenticationFailed, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsEligibleAccount
from apps.accounts.serializers import (
    EmailVerificationConfirmSerializer,
    EmailVerificationRequestSerializer,
    LoginSerializer,
    PasswordChangeSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    RegisterSerializer,
    UserPublicSerializer,
)
from apps.accounts.services import (
    authenticate_with_credentials,
    change_user_password,
    confirm_email_verification,
    confirm_password_reset,
    register_user,
    request_email_verification,
    request_password_reset,
)
from apps.accounts.throttles import (
    EmailVerificationRateThrottle,
    LoginRateThrottle,
    PasswordResetRateThrottle,
    RefreshRateThrottle,
    RegisterRateThrottle,
)
from apps.accounts.tokens import (
    blacklist_refresh_token,
    clear_refresh_cookie,
    rotate_refresh_token,
    set_refresh_cookie,
)


@method_decorator(ensure_csrf_cookie, name="dispatch")
class CsrfBootstrapView(APIView):
    """Issue a CSRF cookie and return the CSRF token for cross-origin cookie calls."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        tags=["Auth"],
        summary="Bootstrap CSRF cookie and token",
        responses={
            200: inline_serializer(
                name="CsrfBootstrapResponse",
                fields={"csrfToken": serializers.CharField()},
            )
        },
    )
    def get(self, request: Request) -> Response:
        return Response({"csrfToken": get_token(request)}, status=status.HTTP_200_OK)


class RegisterView(APIView):
    """Create a new LogBridge user account with pending_verification status."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [RegisterRateThrottle]

    @extend_schema(
        tags=["Auth"],
        summary="Register a new user account",
        request=RegisterSerializer,
        responses={
            201: inline_serializer(
                name="RegisterResponse",
                fields={
                    "user": UserPublicSerializer(),
                    "verification_required": serializers.BooleanField(),
                    "detail": serializers.CharField(),
                },
            ),
            400: OpenApiResponse(description="Validation error."),
            429: OpenApiResponse(description="Too many registration attempts."),
        },
    )
    def post(self, request: Request) -> Response:
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = register_user(
            email=serializer.validated_data["email"],
            password=serializer.validated_data["password"],
        )
        return Response(
            {
                "user": UserPublicSerializer(user).data,
                "verification_required": True,
                "detail": "Account created. Check your email to verify your address.",
            },
            status=status.HTTP_201_CREATED,
        )


@method_decorator(csrf_protect, name="dispatch")
class LoginView(APIView):
    """Authenticate with email + password (CSRF-protected); return access JWT and HttpOnly refresh cookie."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [LoginRateThrottle]

    def get_authenticate_header(self, request: Request) -> str:
        return 'Bearer realm="api"'

    @extend_schema(
        tags=["Auth"],
        summary="Sign in with email and password",
        request=LoginSerializer,
        responses={
            200: inline_serializer(
                name="LoginResponse",
                fields={
                    "access": serializers.CharField(),
                    "token_type": serializers.CharField(),
                    "expires_in": serializers.IntegerField(),
                    "user": UserPublicSerializer(),
                },
            ),
            401: OpenApiResponse(description="Invalid credentials or ineligible account."),
            403: OpenApiResponse(description="CSRF verification failed."),
            429: OpenApiResponse(description="Too many login attempts."),
        },
    )
    def post(self, request: Request) -> Response:
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user, access_token, refresh_token, expires_in = authenticate_with_credentials(
            request=request,
            email=serializer.validated_data["email"],
            password=serializer.validated_data["password"],
        )
        response = Response(
            {
                "access": access_token,
                "token_type": "Bearer",
                "expires_in": expires_in,
                "user": UserPublicSerializer(user).data,
            },
            status=status.HTTP_200_OK,
        )
        set_refresh_cookie(response, refresh_token)
        return response


@method_decorator(csrf_protect, name="dispatch")
class RefreshTokenView(APIView):
    """Rotate HttpOnly refresh cookie (with CSRF check) and issue a new access JWT."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [RefreshRateThrottle]

    def get_authenticate_header(self, request: Request) -> str:
        return 'Bearer realm="api"'

    @extend_schema(
        tags=["Auth"],
        summary="Refresh access token using HttpOnly refresh cookie",
        request=None,
        responses={
            200: inline_serializer(
                name="RefreshResponse",
                fields={
                    "access": serializers.CharField(),
                    "token_type": serializers.CharField(),
                    "expires_in": serializers.IntegerField(),
                },
            ),
            401: OpenApiResponse(description="Missing, revoked, or expired refresh session."),
            403: OpenApiResponse(description="CSRF verification failed."),
        },
    )
    def post(self, request: Request) -> Response:
        raw_refresh_token = request.COOKIES.get(settings.AUTH_REFRESH_COOKIE_NAME)
        if not raw_refresh_token:
            raise AuthenticationFailed(
                "Refresh session cookie is missing.",
                code="missing_refresh_cookie",
            )

        _, access_token, new_refresh_token, expires_in = rotate_refresh_token(raw_refresh_token)

        response = Response(
            {
                "access": access_token,
                "token_type": "Bearer",
                "expires_in": expires_in,
            },
            status=status.HTTP_200_OK,
        )
        set_refresh_cookie(response, new_refresh_token)
        return response


@method_decorator(csrf_protect, name="dispatch")
class LogoutView(APIView):
    """Revoke current HttpOnly refresh token session and clear cookie (CSRF-protected)."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get_authenticate_header(self, request: Request) -> str:
        return 'Bearer realm="api"'

    @extend_schema(
        tags=["Auth"],
        summary="Sign out and revoke current refresh session",
        request=None,
        responses={
            200: inline_serializer(
                name="LogoutResponse",
                fields={"detail": serializers.CharField()},
            ),
            403: OpenApiResponse(description="CSRF verification failed."),
        },
    )
    def post(self, request: Request) -> Response:
        raw_refresh_token = request.COOKIES.get(settings.AUTH_REFRESH_COOKIE_NAME)
        blacklist_refresh_token(raw_refresh_token)
        response = Response(
            {"detail": "Signed out successfully."},
            status=status.HTTP_200_OK,
        )
        clear_refresh_cookie(response)
        return response


class MeView(APIView):
    """Return current authenticated user profile and verification state."""

    permission_classes = [IsAuthenticated, IsEligibleAccount]

    @extend_schema(
        tags=["Auth"],
        summary="Get current authenticated user",
        responses={
            200: inline_serializer(
                name="MeResponse",
                fields={"user": UserPublicSerializer()},
            ),
            401: OpenApiResponse(description="Authentication required."),
        },
    )
    def get(self, request: Request) -> Response:
        return Response(
            {"user": UserPublicSerializer(request.user).data},
            status=status.HTTP_200_OK,
        )


class PasswordChangeView(APIView):
    """Change authenticated user's password and revoke all existing refresh sessions."""

    permission_classes = [IsAuthenticated, IsEligibleAccount]

    @extend_schema(
        tags=["Auth"],
        summary="Change password for authenticated user",
        request=PasswordChangeSerializer,
        responses={
            200: inline_serializer(
                name="PasswordChangeResponse",
                fields={"detail": serializers.CharField()},
            ),
            400: OpenApiResponse(description="Current password incorrect or weak new password."),
            401: OpenApiResponse(description="Authentication required."),
        },
    )
    def post(self, request: Request) -> Response:
        serializer = PasswordChangeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        change_user_password(
            user=request.user,
            current_password=serializer.validated_data["current_password"],
            new_password=serializer.validated_data["new_password"],
        )
        response = Response(
            {
                "detail": (
                    "Password updated. All active sessions have been revoked; "
                    "please sign in again."
                )
            },
            status=status.HTTP_200_OK,
        )
        clear_refresh_cookie(response)
        return response


class PasswordResetRequestView(APIView):
    """Initiate password reset email with constant generic response (no enumeration)."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [PasswordResetRateThrottle]

    @extend_schema(
        tags=["Auth"],
        summary="Request a password reset email",
        request=PasswordResetRequestSerializer,
        responses={
            200: inline_serializer(
                name="PasswordResetRequestResponse",
                fields={"detail": serializers.CharField()},
            ),
            429: OpenApiResponse(description="Too many password reset requests."),
        },
    )
    def post(self, request: Request) -> Response:
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        request_password_reset(email=serializer.validated_data["email"])
        return Response(
            {
                "detail": (
                    "If an eligible account exists for this email, "
                    "password reset instructions have been sent."
                )
            },
            status=status.HTTP_200_OK,
        )


class PasswordResetConfirmView(APIView):
    """Confirm single-use password reset token, update password, and revoke all sessions."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [PasswordResetRateThrottle]

    @extend_schema(
        tags=["Auth"],
        summary="Confirm password reset with single-use token",
        request=PasswordResetConfirmSerializer,
        responses={
            200: inline_serializer(
                name="PasswordResetConfirmResponse",
                fields={"detail": serializers.CharField()},
            ),
            400: OpenApiResponse(description="Invalid/expired token or weak password."),
        },
    )
    def post(self, request: Request) -> Response:
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        confirm_password_reset(
            raw_token=serializer.validated_data["token"],
            new_password=serializer.validated_data["new_password"],
        )
        response = Response(
            {"detail": "Password has been reset successfully. Please sign in with your new password."},
            status=status.HTTP_200_OK,
        )
        clear_refresh_cookie(response)
        return response


class EmailVerificationRequestView(APIView):
    """Request a single-use email verification link (authenticated user or email payload)."""

    permission_classes = [AllowAny]
    throttle_classes = [EmailVerificationRateThrottle]

    @extend_schema(
        tags=["Auth"],
        summary="Request or resend email verification link",
        request=EmailVerificationRequestSerializer,
        responses={
            200: inline_serializer(
                name="EmailVerificationRequestResponse",
                fields={"detail": serializers.CharField()},
            ),
            400: OpenApiResponse(description="Email is required when unauthenticated."),
            429: OpenApiResponse(description="Too many verification requests."),
        },
    )
    def post(self, request: Request) -> Response:
        serializer = EmailVerificationRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data.get("email")

        if not (request.user and request.user.is_authenticated) and not email:
            raise ValidationError({"email": ["Email is required when not authenticated."]})

        request_email_verification(
            authenticated_user=request.user if request.user.is_authenticated else None,
            email=email,
        )
        return Response(
            {
                "detail": (
                    "If the account requires email verification, "
                    "a verification link has been sent."
                )
            },
            status=status.HTTP_200_OK,
        )


class EmailVerificationConfirmView(APIView):
    """Confirm single-use email verification token and activate verified account state."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [EmailVerificationRateThrottle]

    @extend_schema(
        tags=["Auth"],
        summary="Confirm email verification token",
        request=EmailVerificationConfirmSerializer,
        responses={
            200: inline_serializer(
                name="EmailVerificationConfirmResponse",
                fields={
                    "detail": serializers.CharField(),
                    "user": UserPublicSerializer(),
                },
            ),
            400: OpenApiResponse(description="Invalid or expired verification token."),
        },
    )
    def post(self, request: Request) -> Response:
        serializer = EmailVerificationConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = confirm_email_verification(raw_token=serializer.validated_data["token"])
        return Response(
            {
                "detail": "Email address verified successfully.",
                "user": UserPublicSerializer(user).data,
            },
            status=status.HTTP_200_OK,
        )
