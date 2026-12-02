"""Core API views including database-backed health check."""

from __future__ import annotations

import logging

from django.db import DatabaseError, connections
from drf_spectacular.utils import OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

logger = logging.getLogger(__name__)


class HealthCheckView(APIView):
    """Service & database connectivity health probe."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        tags=["System"],
        summary="Health check",
        description="Verifies API responsiveness and active database connectivity.",
        responses={
            200: OpenApiResponse(
                response=inline_serializer(
                    name="HealthOkResponse",
                    fields={
                        "status": serializers.CharField(),
                        "database": serializers.CharField(),
                    },
                ),
                description="API and database are healthy.",
            ),
            503: OpenApiResponse(
                response=inline_serializer(
                    name="HealthErrorResponse",
                    fields={
                        "status": serializers.CharField(),
                        "database": serializers.CharField(),
                    },
                ),
                description="Database connectivity check failed.",
            ),
        },
    )
    def get(self, request: Request) -> Response:
        """Execute a lightweight query against the default database."""
        try:
            with connections["default"].cursor() as cursor:
                cursor.execute("SELECT 1")
                row = cursor.fetchone()
            if not row or row[0] != 1:
                raise DatabaseError("Unexpected health probe query result.")
        except DatabaseError:
            logger.warning("Database health check failed.", exc_info=True)
            return Response(
                {"status": "error", "database": "unavailable"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        return Response(
            {"status": "ok", "database": "connected"},
            status=status.HTTP_200_OK,
        )


class ApiV1RootView(APIView):
    """Versioned API v1 foundation root endpoint."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        tags=["System"],
        summary="API v1 root",
        responses={
            200: inline_serializer(
                name="ApiV1RootResponse",
                fields={
                    "service": serializers.CharField(),
                    "version": serializers.CharField(),
                },
            )
        },
    )
    def get(self, request: Request) -> Response:
        """Return API version metadata."""
        return Response(
            {"service": "logbridge-api", "version": "v1"},
            status=status.HTTP_200_OK,
        )
