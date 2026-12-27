# Generated manually matching Django 5.1.15 schema for apps.incidents L4 Action Items Tracking

import uuid
from datetime import datetime, timezone as dt_timezone

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

LEGACY_PRIORITY_MAP = {
    "P1": "critical",
    "P2": "high",
    "P3": "medium",
    "P4": "low",
}

LEGACY_STATUS_MAP = {
    "open": "open",
    "in_progress": "in_progress",
    "done": "completed",
}


def _parse_legacy_due_date(raw_due_date):
    if not raw_due_date or not isinstance(raw_due_date, str):
        return None
    cleaned = raw_due_date.strip()[:32]
    if not cleaned:
        return None
    try:
        # Handle ISO date YYYY-MM-DD as end-of-day UTC
        if len(cleaned) == 10 and cleaned[4] == "-" and cleaned[7] == "-":
            parsed_date = datetime.strptime(cleaned, "%Y-%m-%d")
            return parsed_date.replace(hour=23, minute=59, second=59, tzinfo=dt_timezone.utc)
        parsed = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=dt_timezone.utc)
        return parsed.astimezone(dt_timezone.utc)
    except (TypeError, ValueError):
        return None


def migrate_legacy_follow_up_tasks(apps, schema_editor):
    """Idempotently migrate PostIncidentReview.follow_up_tasks JSON rows to IncidentActionItem.

    Never deletes or mutates PostIncidentReview.follow_up_tasks so legacy records
    and older clients remain completely intact. Malformed entries are skipped safely.
    """
    PostIncidentReview = apps.get_model("incidents", "PostIncidentReview")
    IncidentActionItem = apps.get_model("incidents", "IncidentActionItem")
    OrganizationMembership = apps.get_model("organizations", "OrganizationMembership")

    now = datetime.now(dt_timezone.utc)

    for review in PostIncidentReview.objects.select_related("incident", "organization").all():
        tasks = review.follow_up_tasks
        if not isinstance(tasks, list) or not tasks:
            continue

        for idx, raw_task in enumerate(tasks):
            if not isinstance(raw_task, dict):
                continue

            title = str(raw_task.get("title") or "").strip()[:240]
            if not title:
                continue

            raw_id = str(raw_task.get("id") or "").strip()
            legacy_task_id = (raw_id or f"legacy-{review.id}-{idx}")[:128]

            raw_status = str(raw_task.get("status") or "open").strip().lower()
            mapped_status = LEGACY_STATUS_MAP.get(raw_status, "open")

            raw_priority = str(raw_task.get("priority") or "P2").strip().upper()
            mapped_priority = LEGACY_PRIORITY_MAP.get(raw_priority, "medium")

            description = str(raw_task.get("description") or "").strip()[:4000]
            due_at = _parse_legacy_due_date(raw_task.get("due_date"))

            assignee_id = None
            assignee_membership_id = None
            raw_owner_id = raw_task.get("owner_membership_id")
            if raw_owner_id:
                try:
                    owner_uuid = uuid.UUID(str(raw_owner_id).strip())
                    membership = (
                        OrganizationMembership.objects.filter(
                            pk=owner_uuid,
                            organization_id=review.organization_id,
                            status="active",
                        )
                        .only("id", "user_id")
                        .first()
                    )
                    if membership is not None:
                        assignee_membership_id = membership.id
                        assignee_id = membership.user_id
                except (TypeError, ValueError):
                    pass

            is_completed = mapped_status == "completed"
            defaults = {
                "organization_id": review.organization_id,
                "post_incident_review_id": review.id,
                "title": title,
                "description": description,
                "status": mapped_status,
                "priority": mapped_priority,
                "category": "reliability",
                "assignee_id": assignee_id,
                "assignee_membership_id": assignee_membership_id,
                "due_at": due_at,
                "started_at": review.updated_at if mapped_status in {"in_progress", "completed"} else None,
                "completed_at": (review.updated_at or now) if is_completed else None,
                "completion_summary": (
                    "Migrated completed follow-up task from legacy Post-Incident Review."
                    if is_completed
                    else ""
                ),
                "requires_verification": True,
                "verification_status": "pending",
                "created_by_id": review.created_by_id,
            }

            IncidentActionItem.objects.get_or_create(
                incident_id=review.incident_id,
                legacy_task_id=legacy_task_id,
                defaults=defaults,
            )


class Migration(migrations.Migration):

    dependencies = [
        ("incidents", "0004_l3_incident_evidence_items"),
        ("organizations", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="incidenttimelineevent",
            name="chk_inc_timeline_valid_type",
        ),
        migrations.AlterField(
            model_name="incidenttimelineevent",
            name="event_type",
            field=models.CharField(
                choices=[
                    ("incident_created", "Incident Created"),
                    ("status_changed", "Status Changed"),
                    ("severity_changed", "Severity Changed"),
                    ("priority_changed", "Priority Changed"),
                    ("assignment_changed", "Assignment Changed"),
                    ("alert_correlated", "Alert Correlated"),
                    ("correlation_updated", "Correlation Updated"),
                    ("root_cause_decision", "Root Cause Decision"),
                    ("affected_service_updated", "Affected Service Updated"),
                    ("postmortem_updated", "Post-Incident Review Updated"),
                    ("evidence_attached", "Evidence Attached"),
                    ("evidence_removed", "Evidence Removed"),
                    ("action_item_created", "Action Item Created"),
                    ("action_item_updated", "Action Item Updated"),
                    ("action_item_assigned", "Action Item Assigned"),
                    ("action_item_status_changed", "Action Item Status Changed"),
                    ("action_item_completed", "Action Item Completed"),
                    ("action_item_verified", "Action Item Verified"),
                    ("action_item_verification_failed", "Action Item Verification Failed"),
                    ("action_item_reopened", "Action Item Reopened"),
                    ("action_item_cancelled", "Action Item Cancelled"),
                    ("note_added", "Note Added"),
                    ("resolution_recorded", "Resolution Recorded"),
                    ("incident_closed", "Incident Closed"),
                ],
                db_index=True,
                max_length=32,
            ),
        ),
        migrations.AddConstraint(
            model_name="incidenttimelineevent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    event_type__in=[
                        "incident_created",
                        "status_changed",
                        "severity_changed",
                        "priority_changed",
                        "assignment_changed",
                        "alert_correlated",
                        "correlation_updated",
                        "root_cause_decision",
                        "affected_service_updated",
                        "postmortem_updated",
                        "evidence_attached",
                        "evidence_removed",
                        "action_item_created",
                        "action_item_updated",
                        "action_item_assigned",
                        "action_item_status_changed",
                        "action_item_completed",
                        "action_item_verified",
                        "action_item_verification_failed",
                        "action_item_reopened",
                        "action_item_cancelled",
                        "note_added",
                        "resolution_recorded",
                        "incident_closed",
                    ]
                ),
                name="chk_inc_timeline_valid_type",
            ),
        ),
        migrations.CreateModel(
            name="IncidentActionItem",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "legacy_task_id",
                    models.CharField(
                        blank=True,
                        db_index=True,
                        default="",
                        max_length=128,
                    ),
                ),
                ("title", models.CharField(max_length=240)),
                ("description", models.TextField(blank=True, default="")),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("open", "Open"),
                            ("in_progress", "In Progress"),
                            ("blocked", "Blocked"),
                            ("completed", "Completed"),
                            ("cancelled", "Cancelled"),
                        ],
                        db_index=True,
                        default="open",
                        max_length=24,
                    ),
                ),
                (
                    "priority",
                    models.CharField(
                        choices=[
                            ("low", "Low"),
                            ("medium", "Medium"),
                            ("high", "High"),
                            ("critical", "Critical"),
                        ],
                        db_index=True,
                        default="medium",
                        max_length=16,
                    ),
                ),
                (
                    "category",
                    models.CharField(
                        choices=[
                            ("reliability", "Reliability"),
                            ("performance", "Performance"),
                            ("security", "Security"),
                            ("infrastructure", "Infrastructure"),
                            ("observability", "Observability"),
                            ("process_improvement", "Process Improvement"),
                        ],
                        db_index=True,
                        default="reliability",
                        max_length=32,
                    ),
                ),
                ("due_at", models.DateTimeField(blank=True, db_index=True, null=True)),
                ("started_at", models.DateTimeField(blank=True, null=True)),
                (
                    "completed_at",
                    models.DateTimeField(blank=True, db_index=True, null=True),
                ),
                ("completion_summary", models.TextField(blank=True, default="")),
                ("cancelled_at", models.DateTimeField(blank=True, null=True)),
                (
                    "cancellation_reason",
                    models.CharField(blank=True, default="", max_length=500),
                ),
                ("requires_verification", models.BooleanField(default=True)),
                (
                    "verification_status",
                    models.CharField(
                        choices=[
                            ("not_required", "Not Required"),
                            ("pending", "Pending Verification"),
                            ("verified", "Verified"),
                            ("failed", "Verification Failed"),
                            ("reopened", "Reopened"),
                        ],
                        db_index=True,
                        default="pending",
                        max_length=24,
                    ),
                ),
                ("verified_at", models.DateTimeField(blank=True, null=True)),
                ("verification_notes", models.TextField(blank=True, default="")),
                ("reopened_at", models.DateTimeField(blank=True, null=True)),
                (
                    "reopen_reason",
                    models.CharField(blank=True, default="", max_length=500),
                ),
                ("last_completion_snapshot", models.JSONField(blank=True, default=dict)),
                (
                    "assignee",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="assigned_incident_action_items",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "assignee_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="assigned_incident_action_items",
                        to="organizations.OrganizationMembership",
                    ),
                ),
                (
                    "cancelled_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="cancelled_incident_action_items",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "completed_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="completed_incident_action_items",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="created_incident_action_items",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "created_by_membership",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="created_incident_action_items",
                        to="organizations.OrganizationMembership",
                    ),
                ),
                (
                    "incident",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="action_items",
                        to="incidents.incident",
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="incident_action_items",
                        to="organizations.Organization",
                    ),
                ),
                (
                    "post_incident_review",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="structured_action_items",
                        to="incidents.postincidentreview",
                    ),
                ),
                (
                    "verified_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="verified_incident_action_items",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "linked_evidence",
                    models.ManyToManyField(
                        blank=True,
                        related_name="action_items",
                        to="incidents.incidentevidenceitem",
                    ),
                ),
            ],
            options={
                "verbose_name": "Incident Action Item",
                "verbose_name_plural": "Incident Action Items",
                "db_table": "incidents_action_item",
                "ordering": ["-created_at", "-id"],
            },
        ),
        migrations.AddIndex(
            model_name="incidentactionitem",
            index=models.Index(
                fields=["organization", "status", "due_at"],
                name="idx_inc_act_org_status_due",
            ),
        ),
        migrations.AddIndex(
            model_name="incidentactionitem",
            index=models.Index(
                fields=["incident", "status", "-created_at"],
                name="idx_inc_act_inc_status_ts",
            ),
        ),
        migrations.AddIndex(
            model_name="incidentactionitem",
            index=models.Index(
                fields=["organization", "assignee_membership", "status"],
                name="idx_inc_act_org_assignee",
            ),
        ),
        migrations.AddIndex(
            model_name="incidentactionitem",
            index=models.Index(
                fields=["organization", "verification_status", "status"],
                name="idx_inc_act_org_verif",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentactionitem",
            constraint=models.UniqueConstraint(
                condition=~models.Q(legacy_task_id=""),
                fields=("incident", "legacy_task_id"),
                name="uniq_incident_action_legacy_task",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentactionitem",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    status__in=[
                        "open",
                        "in_progress",
                        "blocked",
                        "completed",
                        "cancelled",
                    ]
                ),
                name="chk_inc_act_valid_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentactionitem",
            constraint=models.CheckConstraint(
                condition=models.Q(priority__in=["low", "medium", "high", "critical"]),
                name="chk_inc_act_valid_priority",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentactionitem",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    category__in=[
                        "reliability",
                        "performance",
                        "security",
                        "infrastructure",
                        "observability",
                        "process_improvement",
                    ]
                ),
                name="chk_inc_act_valid_category",
            ),
        ),
        migrations.AddConstraint(
            model_name="incidentactionitem",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    verification_status__in=[
                        "not_required",
                        "pending",
                        "verified",
                        "failed",
                        "reopened",
                    ]
                ),
                name="chk_inc_act_valid_verif_status",
            ),
        ),
        migrations.RunPython(
            migrate_legacy_follow_up_tasks,
            migrations.RunPython.noop,
        ),
    ]
