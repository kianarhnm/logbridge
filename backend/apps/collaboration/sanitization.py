"""Deterministic evidence sanitization, redaction, and public-knowledge safety checks.

Security invariants:
- Never touch or serialize RawTelemetryRecord / raw_payload / raw_record.
- Deterministically scrub secrets, credentials, tokens, private keys, emails, and
  internal IPs/hostnames before creating immutable EvidenceShare snapshots.
- Strictly block PUBLIC KnowledgeArticle publication if secret patterns, tenant
  identifiers, internal hostnames/IPs, or personal emails remain present.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from django.core.exceptions import ValidationError

FORBIDDEN_EVIDENCE_KEY_MARKERS: tuple[str, ...] = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "api-key",
    "apikey",
    "auth-token",
    "client-secret",
    "credential",
    "authorization",
    "cookie",
    "set-cookie",
    "private_key",
    "access_key",
    "session_id",
    "raw_payload",
    "raw_record",
    "connection_string",
    "dsn",
)

FORBIDDEN_EXACT_KEYS: frozenset[str] = frozenset({"payload", "raw_payload", "raw_record"})

_REDACTION_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "private_key_block",
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
            re.IGNORECASE,
        ),
        "[REDACTED_PRIVATE_KEY]",
    ),
    (
        "connection_uri",
        re.compile(
            r"(?:postgres(?:ql)?|mysql|redis|mongodb(?:\+srv)?|amqp|mssql)://[^\s:@]+:[^\s@]+@[^\s]+",
            re.IGNORECASE,
        ),
        "[REDACTED_CONNECTION_URI]",
    ),
    (
        "bearer_token",
        re.compile(r"\bBearer\s+[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE),
        "Bearer [REDACTED_TOKEN]",
    ),
    (
        "known_api_token",
        re.compile(
            r"\b(?:sk_live|sk_test|pk_live|pk_test|ghp|gho|glpat|xoxb|xoxp|AKIA)[A-Za-z0-9_\-]{8,}\b"
        ),
        "[REDACTED_SECRET_TOKEN]",
    ),
    (
        "secret_assignment",
        re.compile(
            r"(?i)\b(password|passwd|secret|client_secret|client-secret|api_key|api-key|x-api-key|apikey|token|access_token|refresh_token|auth_token|auth-token|id_token|access_key|session_id|authorization|set-cookie|cookie|private_key|connection_string|dsn)\b"
            r"(\s*[:=]\s*)"
            r"(?!(?:\[REDACTED(?:_[A-Z0-9_]+)?\]|Bearer\s+\[REDACTED_TOKEN\])(?=$|[\s,;'\")\}\]]))"
            r"([^\s,;'\"]+)"
        ),
        r"\1\2[REDACTED]",
    ),
    (
        "email_address",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED_EMAIL]",
    ),
    (
        "internal_ipv4",
        re.compile(
            r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[0-1])\.\d{1,3}\.\d{1,3})\b"
        ),
        "[REDACTED_INTERNAL_IP]",
    ),
    (
        "internal_hostname",
        re.compile(r"\b[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*\.(?:internal|local|corp|lan)\b"),
        "[REDACTED_INTERNAL_HOST]",
    ),
)


def redact_sensitive_text(text: str) -> tuple[str, list[str]]:
    """Apply deterministic redaction patterns to text and return (sanitized, triggered_rules)."""
    if not text:
        return "", []
    cleaned = text
    triggered: list[str] = []
    for rule_name, pattern, replacement in _REDACTION_PATTERNS:
        next_text, count = pattern.subn(replacement, cleaned)
        if count > 0:
            triggered.append(rule_name)
            cleaned = next_text
    return cleaned, triggered


def find_unsafe_patterns(text: str) -> list[str]:
    """Return rule names for any unredacted sensitive patterns present in text."""
    if not text:
        return []
    hits: list[str] = []
    for rule_name, pattern, _ in _REDACTION_PATTERNS:
        if pattern.search(text):
            hits.append(rule_name)
    return hits


def sanitize_structured_value(
    value: Any,
    *,
    triggered_rules: set[str] | None = None,
    redacted_keys: set[str] | None = None,
) -> Any:
    """Recursively strip forbidden keys and redact sensitive values inside JSON structures."""
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, str):
        cleaned, rules = redact_sensitive_text(value)
        if triggered_rules is not None:
            triggered_rules.update(rules)
        return cleaned
    if isinstance(value, list):
        return [
            sanitize_structured_value(
                item,
                triggered_rules=triggered_rules,
                redacted_keys=redacted_keys,
            )
            for item in value
        ]
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for raw_key, raw_val in value.items():
            key_str = str(raw_key)
            lowered = key_str.strip().lower()
            if lowered in FORBIDDEN_EXACT_KEYS or any(
                marker in lowered for marker in FORBIDDEN_EVIDENCE_KEY_MARKERS
            ):
                if redacted_keys is not None:
                    redacted_keys.add(key_str)
                continue
            sanitized[key_str] = sanitize_structured_value(
                raw_val,
                triggered_rules=triggered_rules,
                redacted_keys=redacted_keys,
            )
        return sanitized
    cleaned_str, rules = redact_sensitive_text(str(value))
    if triggered_rules is not None:
        triggered_rules.update(rules)
    return cleaned_str


def validate_sanitized_payload_safe(payload: Any, path: str = "shared_payload") -> None:
    """Verify a JSON payload contains no forbidden keys or unredacted secret values."""
    if isinstance(payload, dict):
        for key, val in payload.items():
            lowered = str(key).strip().lower()
            if lowered in FORBIDDEN_EXACT_KEYS or any(
                marker in lowered for marker in FORBIDDEN_EVIDENCE_KEY_MARKERS
            ):
                raise ValidationError(
                    {path: f"Forbidden key '{key}' is not permitted in sanitized payload."}
                )
            validate_sanitized_payload_safe(val, path=f"{path}.{key}")
    elif isinstance(payload, list):
        for idx, item in enumerate(payload):
            validate_sanitized_payload_safe(item, path=f"{path}[{idx}]")
    elif isinstance(payload, str):
        hits = find_unsafe_patterns(payload)
        if hits:
            raise ValidationError(
                {path: f"Unredacted sensitive content detected ({', '.join(hits)})."}
            )


def compute_payload_digest(payload: dict[str, Any]) -> str:
    """Return canonical 64-char SHA-256 hex digest of a JSON-serializable payload."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def validate_public_knowledge_fields(
    *,
    title: str,
    problem_summary: str,
    symptoms: str,
    root_cause: str,
    resolution_steps: str,
    organization_name: str = "",
    organization_slug: str = "",
) -> None:
    """Strictly reject secrets, PII, internal hosts/IPs, or tenant identifiers before PUBLIC publish."""
    fields = {
        "title": title or "",
        "problem_summary": problem_summary or "",
        "symptoms": symptoms or "",
        "root_cause": root_cause or "",
        "resolution_steps": resolution_steps or "",
    }
    errors: dict[str, list[str]] = {}
    org_tokens: list[str] = []
    if organization_slug and len(organization_slug.strip()) >= 3:
        org_tokens.append(organization_slug.strip().lower())
    if organization_name and len(organization_name.strip()) >= 3:
        org_tokens.append(organization_name.strip().lower())

    for field_name, content in fields.items():
        issues: list[str] = []
        pattern_hits = find_unsafe_patterns(content)
        if pattern_hits:
            issues.append(
                f"Contains unredacted sensitive/internal pattern(s): {', '.join(pattern_hits)}."
            )
        lowered = content.lower()
        for tok in org_tokens:
            if tok in lowered:
                issues.append(
                    "Contains source organization identifier which must be anonymized before PUBLIC publication."
                )
                break
        if issues:
            errors[field_name] = issues

    if errors:
        raise ValidationError(errors)
