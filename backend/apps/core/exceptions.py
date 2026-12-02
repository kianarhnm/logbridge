"""Standardized DRF exception handling for LogBridge APIs."""

from __future__ import annotations

import logging
from typing import Any

from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import Http404
from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

logger = logging.getLogger(__name__)


def logbridge_exception_handler(exc: Exception, context: dict[str, Any]) -> Response:
    """Return consistent JSON error payloads without leaking internal details."""
    if isinstance(exc, DjangoValidationError):
        detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
        return Response(
            {
                "error": {
                    "code": "validation_error",
                    "message": "Invalid input.",
                    "details": detail,
                }
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    if isinstance(exc, Http404):
        return Response(
            {
                "error": {
                    "code": "not_found",
                    "message": "Requested resource was not found.",
                    "details": None,
                }
            },
            status=status.HTTP_404_NOT_FOUND,
        )

    if isinstance(exc, PermissionDenied):
        return Response(
            {
                "error": {
                    "code": "permission_denied",
                    "message": "You do not have permission to perform this action.",
                    "details": None,
                }
            },
            status=status.HTTP_403_FORBIDDEN,
        )

    response = drf_exception_handler(exc, context)
    if response is None:
        logger.exception("Unhandled API exception in %s", context.get("view"))
        return Response(
            {
                "error": {
                    "code": "internal_server_error",
                    "message": "An unexpected internal error occurred.",
                    "details": None,
                }
            },
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    code = exc.get_codes() if isinstance(exc, APIException) else "api_error"
    if isinstance(code, dict | list):
        code = "validation_error"

    message = "Request failed."
    if isinstance(response.data, dict) and isinstance(response.data.get("detail"), str):
        message = response.data["detail"]
    elif isinstance(exc, APIException) and isinstance(exc.default_detail, str):
        message = str(exc.default_detail)

    response.data = {
        "error": {
            "code": str(code),
            "message": message,
            "details": response.data,
        }
    }
    return response
