"""DRF serializers for Operational Intelligence & Analytics API schema documentation."""

from __future__ import annotations

from rest_framework import serializers


class AnalyticsWindowSerializer(serializers.Serializer):
    range = serializers.CharField()
    since = serializers.DateTimeField()
    until = serializers.DateTimeField()
    monitoring_module = serializers.CharField(allow_null=True)
    service_id = serializers.CharField(allow_null=True)


class AnalyticsSummarySerializer(serializers.Serializer):
    total_incidents = serializers.IntegerField()
    active_incidents = serializers.IntegerField()
    open_incidents = serializers.IntegerField()
    acknowledged_incidents = serializers.IntegerField()
    investigating_incidents = serializers.IntegerField()
    resolved_incidents = serializers.IntegerField()
    closed_incidents = serializers.IntegerField()
    resolution_rate_pct = serializers.FloatField()
    mtta_seconds = serializers.FloatField(allow_null=True)
    mttr_seconds = serializers.FloatField(allow_null=True)
    total_alert_occurrences = serializers.IntegerField()
    active_alerts_count = serializers.IntegerField()
    escalated_collaborations_count = serializers.IntegerField()
    approved_resolutions_count = serializers.IntegerField()
    knowledge_articles_count = serializers.IntegerField()
    knowledge_reuse_rate_pct = serializers.FloatField()


class AnalyticsOverviewResponseSerializer(serializers.Serializer):
    organization_slug = serializers.CharField()
    window = AnalyticsWindowSerializer()
    summary = AnalyticsSummarySerializer()
    by_severity = serializers.ListField(child=serializers.DictField())
    by_status = serializers.ListField(child=serializers.DictField())
    by_module = serializers.ListField(child=serializers.DictField())
    trend = serializers.DictField()
    top_services = serializers.ListField(child=serializers.DictField())
    recurring_patterns = serializers.ListField(child=serializers.DictField())
    insights = serializers.ListField(child=serializers.DictField())
