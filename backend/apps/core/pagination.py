"""Standardized DRF pagination classes for LogBridge."""

from rest_framework.pagination import PageNumberPagination


class StandardResultsSetPagination(PageNumberPagination):
    """Default page-number pagination with bounded page size."""

    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100
