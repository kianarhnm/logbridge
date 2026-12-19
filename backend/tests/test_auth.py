"""Phase 2 & 2.1 security-hardened authentication, verification, and session tests."""

from __future__ import annotations

import importlib
import logging
import re
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.core.exceptions import ValidationError as DjangoValidationError
from django.test import override_settings
from django.utils import timezone
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.test import APIClient, APIRequestFactory, force_authenticate
from rest_framework.views import APIView
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.admin import LogBridgeUserAdminChangeForm
from apps.accounts.models import EmailVerificationToken, PasswordResetToken
from apps.accounts.models import User as AccountUser
from apps.accounts.permissions import IsVerifiedAccount
from apps.accounts.tokens import hash_security_token, issue_token_pair_for_user

User = get_user_model()


def _extract_token_from_email_body(body: str) -> str:
    """Extract query param ?token=... from transactional email body."""
    match = re.search(r"https?://\S+", body)
    assert match is not None, "Expected verification/reset URL in email body."
    parsed = urlparse(match.group(0))
    tokens = parse_qs(parsed.query).get("token", [])
    assert len(tokens) == 1
    return tokens[0]


def _bootstrap_csrf(client: APIClient) -> str:
    """Call /api/v1/auth/csrf/ and return the issued CSRF token."""
    resp = client.get("/api/v1/auth/csrf/")
    assert resp.status_code == 200
    csrf_token = resp.json()["csrfToken"]
    assert csrf_token
    assert settings.CSRF_COOKIE_NAME in resp.cookies
    return csrf_token


def _create_verified_user(*, email: str, password: str) -> AccountUser:
    """Create a verified active user adhering to verification consistency invariants."""
    return User.objects.create_user(
        email=email,
        password=password,
        account_status=AccountUser.AccountStatus.ACTIVE,
        is_email_verified=True,
        email_verified_at=timezone.now(),
    )


@pytest.fixture(autouse=True)
def _clear_throttle_cache() -> None:
    cache.clear()


@pytest.mark.django_db
def test_register_creates_pending_user_sends_verification_and_hides_secrets(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Registration normalizes email, hashes password, creates pending account, and hides secrets."""
    caplog.set_level(logging.INFO)
    client = APIClient()
    raw_password = "StrongLogBridgePassword!2026"

    response = client.post(
        "/api/v1/auth/register/",
        {"email": "  New.Operator@LogBridge.Example ", "password": raw_password},
        format="json",
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["verification_required"] is True
    user_data = payload["user"]
    assert user_data["email"] == "new.operator@logbridge.example"
    assert user_data["account_status"] == AccountUser.AccountStatus.PENDING_VERIFICATION
    assert user_data["email_verified"] is False
    assert user_data["email_verified_at"] is None

    forbidden_keys = {"password", "refresh", "access", "token", "is_staff", "is_superuser"}
    assert forbidden_keys.isdisjoint(payload.keys())
    assert forbidden_keys.isdisjoint(user_data.keys())

    user = User.objects.get(email="new.operator@logbridge.example")
    assert user.password != raw_password
    assert user.check_password(raw_password) is True
    assert user.is_email_verified is False
    assert user.email_verified_at is None
    assert user.is_staff is False
    assert user.is_superuser is False

    assert len(mail.outbox) == 1
    raw_token = _extract_token_from_email_body(mail.outbox[0].body)
    assert raw_token not in response.content.decode("utf-8")
    assert raw_token not in caplog.text
    assert raw_password not in caplog.text

    stored_token = EmailVerificationToken.objects.get(user=user)
    assert stored_token.token_hash == hash_security_token(raw_token)
    assert stored_token.token_hash != raw_token


@pytest.mark.django_db
def test_register_rejects_duplicate_normalized_email_and_weak_password() -> None:
    """Duplicate normalized emails and weak passwords are rejected."""
    _create_verified_user(email="ops@example.com", password="ValidPassword!12345")
    client = APIClient()

    dup_response = client.post(
        "/api/v1/auth/register/",
        {"email": "  OPS@Example.COM ", "password": "AnotherStrongPassword!123"},
        format="json",
    )
    assert dup_response.status_code == 400

    weak_response = client.post(
        "/api/v1/auth/register/",
        {"email": "fresh@example.com", "password": "short"},
        format="json",
    )
    assert weak_response.status_code == 400


@pytest.mark.django_db
def test_login_requires_csrf_and_rejects_missing_csrf_token() -> None:
    """POST /login/ must reject requests lacking a CSRF token and not issue cookies."""
    raw_password = "CsrfProtectedLogin!2026"
    _create_verified_user(email="csrflogin@example.com", password=raw_password)

    client = APIClient(enforce_csrf_checks=True)
    missing_csrf = client.post(
        "/api/v1/auth/login/",
        {"email": "csrflogin@example.com", "password": raw_password},
        format="json",
    )
    assert missing_csrf.status_code == 403
    assert settings.AUTH_REFRESH_COOKIE_NAME not in missing_csrf.cookies

    csrf_token = _bootstrap_csrf(client)
    valid_login = client.post(
        "/api/v1/auth/login/",
        {"email": "csrflogin@example.com", "password": raw_password},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert valid_login.status_code == 200
    assert settings.AUTH_REFRESH_COOKIE_NAME in valid_login.cookies


@pytest.mark.django_db
def test_login_success_sets_httponly_cookie_and_omits_refresh_from_json(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Successful login returns access JWT in JSON and refresh JWT strictly in HttpOnly cookie."""
    caplog.set_level(logging.INFO)
    raw_password = "CorrectHorseBattery!2026"
    _create_verified_user(email="verified@example.com", password=raw_password)

    client = APIClient(enforce_csrf_checks=True)
    csrf_token = _bootstrap_csrf(client)
    response = client.post(
        "/api/v1/auth/login/",
        {"email": "  VERIFIED@EXAMPLE.COM ", "password": raw_password},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )

    assert response.status_code == 200
    body = response.json()
    assert isinstance(body["access"], str) and len(body["access"]) > 20
    assert body["token_type"] == "Bearer"
    assert body["expires_in"] > 0
    assert "refresh" not in body
    assert "refresh_token" not in body
    assert body["user"]["email"] == "verified@example.com"
    assert body["user"]["email_verified"] is True

    cookie = response.cookies[settings.AUTH_REFRESH_COOKIE_NAME]
    assert cookie.value
    assert bool(cookie["httponly"]) is True
    assert cookie["path"] == settings.AUTH_REFRESH_COOKIE_PATH
    assert raw_password not in caplog.text


@pytest.mark.django_db
@pytest.mark.parametrize(
    "status_value,is_active_flag",
    [
        (AccountUser.AccountStatus.SUSPENDED, True),
        (AccountUser.AccountStatus.DEACTIVATED, True),
        (AccountUser.AccountStatus.ACTIVE, False),
    ],
)
def test_suspended_deactivated_and_inactive_accounts_cannot_authenticate(
    status_value: str,
    is_active_flag: bool,
) -> None:
    """Suspended, deactivated, and inactive accounts are rejected on login, refresh, and Bearer auth."""
    raw_password = "StrongAccountPassword!99"
    user = _create_verified_user(email="blocked@example.com", password=raw_password)
    access_token, refresh_token, _ = issue_token_pair_for_user(user)

    user.account_status = status_value
    user.is_active = is_active_flag
    user.save()

    client = APIClient(enforce_csrf_checks=True)
    csrf_token = _bootstrap_csrf(client)

    login_resp = client.post(
        "/api/v1/auth/login/",
        {"email": "blocked@example.com", "password": raw_password},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert login_resp.status_code == 401
    assert settings.AUTH_REFRESH_COOKIE_NAME not in login_resp.cookies

    client.cookies[settings.AUTH_REFRESH_COOKIE_NAME] = refresh_token
    refresh_resp = client.post(
        "/api/v1/auth/refresh/",
        {},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert refresh_resp.status_code == 401

    client.credentials(HTTP_AUTHORIZATION=f"Bearer {access_token}")
    me_resp = client.get("/api/v1/auth/me/")
    assert me_resp.status_code == 401


@pytest.mark.django_db
def test_login_invalid_credentials_returns_generic_401() -> None:
    """Wrong password and unknown email produce identical generic 401 failures."""
    _create_verified_user(email="known@example.com", password="ValidPassword!2026")
    client = APIClient(enforce_csrf_checks=True)
    csrf_token = _bootstrap_csrf(client)

    bad_pw = client.post(
        "/api/v1/auth/login/",
        {"email": "known@example.com", "password": "WrongPassword!999"},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    unknown = client.post(
        "/api/v1/auth/login/",
        {"email": "unknown@example.com", "password": "WrongPassword!999"},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert bad_pw.status_code == 401
    assert unknown.status_code == 401
    assert bad_pw.json()["error"]["code"] == unknown.json()["error"]["code"] == "invalid_credentials"


@pytest.mark.django_db
def test_unverified_account_policy_allows_auth_self_service_but_blocks_verified_routes() -> None:
    """Unverified accounts can access /me/ and verification, while IsVerifiedAccount denies 403."""
    raw_password = "PendingUserPassword!2026"
    user = User.objects.create_user(
        email="pending@example.com",
        password=raw_password,
        account_status=AccountUser.AccountStatus.PENDING_VERIFICATION,
        is_email_verified=False,
        email_verified_at=None,
    )
    client = APIClient(enforce_csrf_checks=True)
    csrf_token = _bootstrap_csrf(client)
    login_resp = client.post(
        "/api/v1/auth/login/",
        {"email": "pending@example.com", "password": raw_password},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert login_resp.status_code == 200
    access = login_resp.json()["access"]

    client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
    me_resp = client.get("/api/v1/auth/me/")
    assert me_resp.status_code == 200
    assert me_resp.json()["user"]["account_status"] == AccountUser.AccountStatus.PENDING_VERIFICATION
    assert me_resp.json()["user"]["email_verified"] is False

    class VerifiedOnlyView(APIView):
        permission_classes: list[type[BasePermission]] = [IsVerifiedAccount]

        def get(self, request: Request) -> Response:
            return Response({"ok": True})

    factory = APIRequestFactory()
    drf_request = factory.get("/api/v1/protected/")
    force_authenticate(drf_request, user=user)
    restricted_resp = VerifiedOnlyView.as_view()(drf_request)
    assert restricted_resp.status_code == 403


@pytest.mark.django_db
def test_conflicting_email_verification_states_are_prevented() -> None:
    """Model save/clean and admin form reject inconsistent verification states."""
    with pytest.raises(DjangoValidationError):
        User.objects.create_user(
            email="conflict1@example.com",
            password="ValidPassword!2026",
            account_status=AccountUser.AccountStatus.ACTIVE,
            is_email_verified=True,
            email_verified_at=None,
        )

    with pytest.raises(DjangoValidationError):
        User.objects.create_user(
            email="conflict2@example.com",
            password="ValidPassword!2026",
            account_status=AccountUser.AccountStatus.ACTIVE,
            is_email_verified=False,
            email_verified_at=timezone.now(),
        )

    with pytest.raises(DjangoValidationError):
        User.objects.create_user(
            email="conflict3@example.com",
            password="ValidPassword!2026",
            account_status=AccountUser.AccountStatus.PENDING_VERIFICATION,
            is_email_verified=True,
            email_verified_at=timezone.now(),
        )

    pending = User.objects.create_user(
        email="admincheck@example.com",
        password="ValidPassword!2026",
        account_status=AccountUser.AccountStatus.PENDING_VERIFICATION,
    )
    form = LogBridgeUserAdminChangeForm(
        data={
            "email": pending.email,
            "account_status": AccountUser.AccountStatus.PENDING_VERIFICATION,
            "is_email_verified": True,
            "email_verified_at": timezone.now().isoformat(),
            "is_active": True,
            "password": pending.password,
        },
        instance=pending,
    )
    assert form.is_valid() is False


@pytest.mark.django_db
@pytest.mark.parametrize(
    "blocked_status",
    [
        AccountUser.AccountStatus.SUSPENDED,
        AccountUser.AccountStatus.DEACTIVATED,
    ],
)
def test_suspended_or_deactivated_account_cannot_complete_verification(
    blocked_status: str,
) -> None:
    """Verification fails cleanly without mutating suspended/deactivated accounts or burning token."""
    client = APIClient()
    reg_resp = client.post(
        "/api/v1/auth/register/",
        {"email": "verifyblocked@example.com", "password": "StrongVerifyPass!2026"},
        format="json",
    )
    assert reg_resp.status_code == 201
    raw_token = _extract_token_from_email_body(mail.outbox[0].body)

    user = User.objects.get(email="verifyblocked@example.com")
    user.account_status = blocked_status
    user.save(update_fields=["account_status", "updated_at"])

    confirm_resp = client.post(
        "/api/v1/auth/email/verification/confirm/",
        {"token": raw_token},
        format="json",
    )
    assert confirm_resp.status_code == 400

    user.refresh_from_db()
    assert user.account_status == blocked_status
    assert user.is_email_verified is False
    assert user.email_verified_at is None
    token_obj = EmailVerificationToken.objects.get(token_hash=hash_security_token(raw_token))
    assert token_obj.used_at is None


@pytest.mark.django_db
def test_refresh_rotation_blacklists_previous_token_and_enforces_csrf() -> None:
    """Refresh requires CSRF, rotates cookie token, writes BlacklistedToken, and rejects reuse."""
    raw_password = "RefreshRotationPass!2026"
    _create_verified_user(email="rotate@example.com", password=raw_password)

    client = APIClient(enforce_csrf_checks=True)
    csrf_token = _bootstrap_csrf(client)
    login_resp = client.post(
        "/api/v1/auth/login/",
        {"email": "rotate@example.com", "password": raw_password},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert login_resp.status_code == 200
    first_refresh = login_resp.cookies[settings.AUTH_REFRESH_COOKIE_NAME].value
    first_jti = RefreshToken(first_refresh)["jti"]

    # Missing CSRF token must be rejected with 403.
    no_csrf_resp = client.post("/api/v1/auth/refresh/", {}, format="json")
    assert no_csrf_resp.status_code == 403

    refresh_resp = client.post(
        "/api/v1/auth/refresh/",
        {},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert refresh_resp.status_code == 200
    body = refresh_resp.json()
    assert "access" in body and "refresh" not in body
    rotated_refresh = refresh_resp.cookies[settings.AUTH_REFRESH_COOKIE_NAME].value
    assert rotated_refresh != first_refresh
    assert BlacklistedToken.objects.filter(token__jti=first_jti).exists() is True

    # Replaying the prior refresh token must fail 401 due to blacklisting.
    client.cookies[settings.AUTH_REFRESH_COOKIE_NAME] = first_refresh
    replay_resp = client.post(
        "/api/v1/auth/refresh/",
        {},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert replay_resp.status_code == 401


@pytest.mark.django_db
def test_single_session_logout_blacklists_current_token_only() -> None:
    """Logout revokes current refresh token via BlacklistedToken without killing other sessions."""
    raw_password = "LogoutSessionPass!2026"
    user = _create_verified_user(email="logout@example.com", password=raw_password)
    _, second_session_refresh, _ = issue_token_pair_for_user(user)
    second_jti = RefreshToken(second_session_refresh)["jti"]

    client = APIClient(enforce_csrf_checks=True)
    csrf_token = _bootstrap_csrf(client)
    login_resp = client.post(
        "/api/v1/auth/login/",
        {"email": "logout@example.com", "password": raw_password},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    first_refresh = login_resp.cookies[settings.AUTH_REFRESH_COOKIE_NAME].value
    first_jti = RefreshToken(first_refresh)["jti"]

    assert client.post("/api/v1/auth/logout/", {}, format="json").status_code == 403

    logout_resp = client.post(
        "/api/v1/auth/logout/",
        {},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert logout_resp.status_code == 200
    assert logout_resp.cookies[settings.AUTH_REFRESH_COOKIE_NAME].value == ""
    assert BlacklistedToken.objects.filter(token__jti=first_jti).exists() is True
    assert BlacklistedToken.objects.filter(token__jti=second_jti).exists() is False

    # Logged-out session token cannot refresh, while second independent session remains valid.
    client.cookies[settings.AUTH_REFRESH_COOKIE_NAME] = first_refresh
    assert (
        client.post(
            "/api/v1/auth/refresh/",
            {},
            format="json",
            HTTP_X_CSRFTOKEN=csrf_token,
        ).status_code
        == 401
    )

    client.cookies[settings.AUTH_REFRESH_COOKIE_NAME] = second_session_refresh
    assert (
        client.post(
            "/api/v1/auth/refresh/",
            {},
            format="json",
            HTTP_X_CSRFTOKEN=csrf_token,
        ).status_code
        == 200
    )


@pytest.mark.django_db
def test_password_change_validates_and_revokes_all_sessions() -> None:
    """Password change enforces validators, increments auth_token_version, and blacklists all tokens."""
    old_pw = "InitialStrongPass!2026"
    new_pw = "RotatedStrongPass!2027"
    user = _create_verified_user(email="pwchange@example.com", password=old_pw)
    _, second_refresh, _ = issue_token_pair_for_user(user)
    initial_version = user.auth_token_version

    client = APIClient(enforce_csrf_checks=True)
    csrf_token = _bootstrap_csrf(client)
    login_resp = client.post(
        "/api/v1/auth/login/",
        {"email": "pwchange@example.com", "password": old_pw},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    access_token = login_resp.json()["access"]
    first_refresh = login_resp.cookies[settings.AUTH_REFRESH_COOKIE_NAME].value

    client.credentials(HTTP_AUTHORIZATION=f"Bearer {access_token}")

    wrong_current = client.post(
        "/api/v1/auth/password/change/",
        {"current_password": "WrongPassword!99", "new_password": new_pw},
        format="json",
    )
    assert wrong_current.status_code == 400

    ok_resp = client.post(
        "/api/v1/auth/password/change/",
        {"current_password": old_pw, "new_password": new_pw},
        format="json",
    )
    assert ok_resp.status_code == 200

    user.refresh_from_db()
    assert user.check_password(new_pw) is True
    assert user.auth_token_version == initial_version + 1
    outstanding_count = OutstandingToken.objects.filter(user=user).count()
    blacklisted_count = BlacklistedToken.objects.filter(token__user=user).count()
    assert outstanding_count >= 2
    assert blacklisted_count == outstanding_count

    assert client.get("/api/v1/auth/me/").status_code == 401
    for tok in (first_refresh, second_refresh):
        client.cookies[settings.AUTH_REFRESH_COOKIE_NAME] = tok
        assert (
            client.post(
                "/api/v1/auth/refresh/",
                {},
                format="json",
                HTTP_X_CSRFTOKEN=csrf_token,
            ).status_code
            == 401
        )


@pytest.mark.django_db
def test_password_reset_prevents_enumeration_is_single_use_and_revokes_sessions() -> None:
    """Password reset hides existence, uses single-use expiring tokens, and blacklists all sessions."""
    old_pw = "BeforeResetPass!2026"
    new_pw = "AfterResetPass!2027"
    user = _create_verified_user(email="resetme@example.com", password=old_pw)
    old_access, old_refresh, _ = issue_token_pair_for_user(user)
    _, second_refresh, _ = issue_token_pair_for_user(user)
    initial_version = user.auth_token_version

    client = APIClient(enforce_csrf_checks=True)
    csrf_token = _bootstrap_csrf(client)

    unknown_resp = client.post(
        "/api/v1/auth/password/reset/request/",
        {"email": "nobody@example.com"},
        format="json",
    )
    known_resp = client.post(
        "/api/v1/auth/password/reset/request/",
        {"email": "resetme@example.com"},
        format="json",
    )
    assert unknown_resp.status_code == 200
    assert known_resp.status_code == 200
    assert unknown_resp.json() == known_resp.json()
    assert len(mail.outbox) == 1

    raw_reset_token = _extract_token_from_email_body(mail.outbox[0].body)

    reset_row = PasswordResetToken.objects.get(token_hash=hash_security_token(raw_reset_token))
    reset_row.expires_at = timezone.now() - timedelta(minutes=1)
    reset_row.save(update_fields=["expires_at"])
    assert (
        client.post(
            "/api/v1/auth/password/reset/confirm/",
            {"token": raw_reset_token, "new_password": new_pw},
            format="json",
        ).status_code
        == 400
    )
    reset_row.expires_at = timezone.now() + timedelta(minutes=15)
    reset_row.save(update_fields=["expires_at"])

    weak_confirm = client.post(
        "/api/v1/auth/password/reset/confirm/",
        {"token": raw_reset_token, "new_password": "123"},
        format="json",
    )
    assert weak_confirm.status_code == 400

    confirm_resp = client.post(
        "/api/v1/auth/password/reset/confirm/",
        {"token": raw_reset_token, "new_password": new_pw},
        format="json",
    )
    assert confirm_resp.status_code == 200

    user.refresh_from_db()
    assert user.auth_token_version == initial_version + 1
    assert BlacklistedToken.objects.filter(token__user=user).count() == (
        OutstandingToken.objects.filter(user=user).count()
    )

    replay_resp = client.post(
        "/api/v1/auth/password/reset/confirm/",
        {"token": raw_reset_token, "new_password": "AnotherPassword!999"},
        format="json",
    )
    assert replay_resp.status_code == 400

    client.credentials(HTTP_AUTHORIZATION=f"Bearer {old_access}")
    assert client.get("/api/v1/auth/me/").status_code == 401
    client.credentials()
    for tok in (old_refresh, second_refresh):
        client.cookies[settings.AUTH_REFRESH_COOKIE_NAME] = tok
        assert (
            client.post(
                "/api/v1/auth/refresh/",
                {},
                format="json",
                HTTP_X_CSRFTOKEN=csrf_token,
            ).status_code
            == 401
        )


@pytest.mark.django_db
def test_email_verification_expiry_single_use_and_resend_revocation() -> None:
    """Verification transitions pending_verification -> active, sets timestamps, and rejects replay/expiry."""
    client = APIClient()
    reg_resp = client.post(
        "/api/v1/auth/register/",
        {"email": "verifyme@example.com", "password": "StrongVerifyPass!2026"},
        format="json",
    )
    assert reg_resp.status_code == 201
    first_token = _extract_token_from_email_body(mail.outbox[0].body)

    resend_resp = client.post(
        "/api/v1/auth/email/verification/request/",
        {"email": "verifyme@example.com"},
        format="json",
    )
    assert resend_resp.status_code == 200
    assert len(mail.outbox) == 2
    second_token = _extract_token_from_email_body(mail.outbox[1].body)

    assert (
        client.post(
            "/api/v1/auth/email/verification/confirm/",
            {"token": first_token},
            format="json",
        ).status_code
        == 400
    )

    ev_row = EmailVerificationToken.objects.get(token_hash=hash_security_token(second_token))
    ev_row.expires_at = timezone.now() - timedelta(minutes=1)
    ev_row.save(update_fields=["expires_at"])

    assert (
        client.post(
            "/api/v1/auth/email/verification/confirm/",
            {"token": second_token},
            format="json",
        ).status_code
        == 400
    )

    ev_row.expires_at = timezone.now() + timedelta(minutes=30)
    ev_row.save(update_fields=["expires_at"])

    ok_resp = client.post(
        "/api/v1/auth/email/verification/confirm/",
        {"token": second_token},
        format="json",
    )
    assert ok_resp.status_code == 200
    user_payload = ok_resp.json()["user"]
    assert user_payload["account_status"] == AccountUser.AccountStatus.ACTIVE
    assert user_payload["email_verified"] is True
    assert user_payload["email_verified_at"] is not None

    user = User.objects.get(email="verifyme@example.com")
    assert user.account_status == AccountUser.AccountStatus.ACTIVE
    assert user.is_email_verified is True
    assert user.email_verified_at is not None

    replay_resp = client.post(
        "/api/v1/auth/email/verification/confirm/",
        {"token": second_token},
        format="json",
    )
    assert replay_resp.status_code == 400


@pytest.mark.django_db
@override_settings(
    REST_FRAMEWORK={
        **settings.REST_FRAMEWORK,
        "DEFAULT_THROTTLE_RATES": {
            **settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"],
            "auth_login": "2/minute",
        },
    }
)
def test_login_throttling_blocks_excessive_attempts() -> None:
    """Rapid repeated login attempts trigger DRF 429 throttling."""
    _create_verified_user(email="throttle@example.com", password="ValidPassword!2026")
    client = APIClient(enforce_csrf_checks=True)
    csrf_token = _bootstrap_csrf(client)

    for _ in range(2):
        resp = client.post(
            "/api/v1/auth/login/",
            {"email": "throttle@example.com", "password": "WrongPassword!1"},
            format="json",
            HTTP_X_CSRFTOKEN=csrf_token,
        )
        assert resp.status_code == 401

    throttled = client.post(
        "/api/v1/auth/login/",
        {"email": "throttle@example.com", "password": "WrongPassword!1"},
        format="json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )
    assert throttled.status_code == 429
    assert throttled.json()["error"]["code"] == "throttled"


def test_cross_origin_cors_and_prod_cookie_configurations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify credentialed CORS/CSRF defaults and production Scenario A / B cookie settings."""
    assert settings.CORS_ALLOW_CREDENTIALS is True
    assert "x-csrftoken" in [h.lower() for h in settings.CORS_ALLOW_HEADERS]
    assert "authorization" in [h.lower() for h in settings.CORS_ALLOW_HEADERS]
    assert "x-correlation-id" in [h.lower() for h in settings.CORS_ALLOW_HEADERS]
    exposed = [h.lower() for h in settings.CORS_EXPOSE_HEADERS]
    assert "retry-after" in exposed
    assert "x-correlation-id" in exposed
    assert "x-response-time-ms" in exposed
    assert settings.AUTH_REFRESH_COOKIE_PATH == "/api/v1/auth/"

    monkeypatch.setenv("DJANGO_SECRET_KEY", "test-production-secret-key-at-least-32-chars")
    monkeypatch.setenv("ALLOWED_HOSTS", "api.example.test")
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "https://app.example.test")
    monkeypatch.setenv("CSRF_TRUSTED_ORIGINS", "https://app.example.test,https://api.example.test")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@db.example.test:5432/logbridge")
    monkeypatch.setenv("REDIS_URL", "redis://cache.example.test:6379/0")

    # Scenario A: separate cross-site origins default to SameSite=None + Secure=True.
    monkeypatch.delenv("AUTH_REFRESH_COOKIE_SAMESITE", raising=False)
    monkeypatch.delenv("CSRF_COOKIE_SAMESITE", raising=False)
    import config.settings.prod as prod_mod

    importlib.reload(prod_mod)
    assert prod_mod.AUTH_REFRESH_COOKIE_SECURE is True
    assert prod_mod.CSRF_COOKIE_SECURE is True
    assert prod_mod.AUTH_REFRESH_COOKIE_SAMESITE == "None"
    assert prod_mod.CSRF_COOKIE_SAMESITE == "None"

    # Scenario B: same-site custom subdomains use SameSite=Lax + Secure=True.
    monkeypatch.setenv("AUTH_REFRESH_COOKIE_SAMESITE", "Lax")
    monkeypatch.setenv("CSRF_COOKIE_SAMESITE", "Lax")
    importlib.reload(prod_mod)
    assert prod_mod.AUTH_REFRESH_COOKIE_SECURE is True
    assert prod_mod.CSRF_COOKIE_SECURE is True
    assert prod_mod.AUTH_REFRESH_COOKIE_SAMESITE == "Lax"
    assert prod_mod.CSRF_COOKIE_SAMESITE == "Lax"

    # Invalid SameSite fails fast rather than silently falling back.
    monkeypatch.setenv("AUTH_REFRESH_COOKIE_SAMESITE", "Invalid")
    with pytest.raises(ImproperlyConfigured, match="AUTH_REFRESH_COOKIE_SAMESITE"):
        importlib.reload(prod_mod)


@pytest.mark.django_db
def test_platform_admin_flag_exposed_safely_without_internal_flags() -> None:
    """Verified superusers receive is_platform_admin=True while is_staff and is_superuser stay hidden."""
    raw_password = "PlatformAdminSecret!2026"
    normal_user = _create_verified_user(email="regular.member@example.com", password=raw_password)
    admin_user = User.objects.create_user(
        email="root.operator@example.com",
        password=raw_password,
        account_status=AccountUser.AccountStatus.ACTIVE,
        is_email_verified=True,
        email_verified_at=timezone.now(),
        is_superuser=True,
        is_staff=True,
    )

    client = APIClient()
    normal_token, _, _ = issue_token_pair_for_user(normal_user)
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {normal_token}")
    normal_me = client.get("/api/v1/auth/me/").json()["user"]
    assert normal_me["is_platform_admin"] is False
    assert "is_superuser" not in normal_me
    assert "is_staff" not in normal_me

    admin_token, _, _ = issue_token_pair_for_user(admin_user)
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {admin_token}")
    admin_me = client.get("/api/v1/auth/me/").json()["user"]
    assert admin_me["is_platform_admin"] is True
    assert "is_superuser" not in admin_me
    assert "is_staff" not in admin_me

