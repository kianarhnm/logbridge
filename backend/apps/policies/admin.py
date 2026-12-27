"""Django admin registrations for L8 Operational Policy Engine models."""

from django.contrib import admin

from apps.policies.models import (
    OperationalPolicy,
    PolicyEvaluation,
    PolicyExecution,
    PolicyRevision,
)


@admin.register(OperationalPolicy)
class OperationalPolicyAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "category", "status", "severity", "current_version", "updated_at")
    list_filter = ("category", "status", "severity")
    search_fields = ("name", "description")
    readonly_fields = ("created_at", "updated_at", "current_version")


@admin.register(PolicyRevision)
class PolicyRevisionAdmin(admin.ModelAdmin):
    list_display = ("policy", "version", "category", "status", "created_by", "created_at")
    list_filter = ("category", "status")
    readonly_fields = [f.name for f in PolicyRevision._meta.fields]


@admin.register(PolicyEvaluation)
class PolicyEvaluationAdmin(admin.ModelAdmin):
    list_display = ("policy", "evaluation_status", "condition_result", "execution_mode", "evaluated_at")
    list_filter = ("evaluation_status", "execution_mode")
    readonly_fields = [f.name for f in PolicyEvaluation._meta.fields]


@admin.register(PolicyExecution)
class PolicyExecutionAdmin(admin.ModelAdmin):
    list_display = ("policy", "action_type", "status", "requires_approval", "attempt_count", "created_at")
    list_filter = ("action_type", "status", "requires_approval")
    readonly_fields = ("created_at", "updated_at")
