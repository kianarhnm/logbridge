/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import { DetectedSensitiveEntity, SanitizedArtifact } from '../types';

export interface SanitizationResult {
  originalText: string;
  sanitizedText: string;
  detectedEntities: DetectedSensitiveEntity[];
  contentDigest: string;
  sanitizedAt: string;
  isSanitized: boolean;
  disclaimer: {
    fa: string;
    en: string;
  };
}

const PATTERNS: {
  type: string;
  regex: RegExp;
  maskGenerator: (match: string, idx: number) => string;
  reason: { fa: string; en: string };
}[] = [
  {
    type: 'jwt_token',
    regex: /eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9._-]{10,}\.[A-Za-z0-9._-]{10,}/g,
    maskGenerator: () => '[REDACTED_JWT_TOKEN]',
    reason: {
      fa: 'شناسایی توکن احراز هویت JWT حاوی ادعاهای نشست کاربر',
      en: 'Detected signed JWT structure carrying session claims and identity',
    },
  },
  {
    type: 'database_uri',
    regex: /(postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis):\/\/[^\s"'<>]+/gi,
    maskGenerator: () => '[REDACTED_DB_CONNECTION_STRING]',
    reason: {
      fa: 'رشته اتصال پایگاه‌داده شامل نام کاربری، گذرواژه و آدرس میزبان داخلی',
      en: 'Database connection URI containing credentials, internal host, and port',
    },
  },
  {
    type: 'private_key',
    regex: /-----BEGIN\s+([A-Z\s]+)?PRIVATE\s+KEY-----[\s\S]*?-----END\s+([A-Z\s]+)?PRIVATE\s+KEY-----/g,
    maskGenerator: () => '[REDACTED_PRIVATE_CRYPTOGRAPHIC_KEY]',
    reason: {
      fa: 'کلید خصوصی رمزنگاری سرور',
      en: 'Private asymmetric cryptographic certificate key',
    },
  },
  {
    type: 'api_credential',
    regex: /(?:bearer\s+[A-Za-z0-9\-_.]{24,}|api[_-]?key["':=\s]+([A-Za-z0-9_\-]{16,})|auth[_-]?token["':=\s]+([A-Za-z0-9_\-]{16,}))/gi,
    maskGenerator: () => '[REDACTED_API_CREDENTIAL]',
    reason: {
      fa: 'کلید دسترسی API یا توکن احراز هویت سرویس',
      en: 'API secret access token or service bearer credentials',
    },
  },
  {
    type: 'password',
    regex: /(?:password|passwd|pwd|secret)["':=\s]+([^\s,;'"\]\}]+)/gi,
    maskGenerator: () => 'password="[REDACTED_PASSWORD]"',
    reason: {
      fa: 'گذرواژه یا مقدار محرمانه در پارامترهای لاگ',
      en: 'Plaintext password or secret parameter in telemetry trace',
    },
  },
  {
    type: 'private_ip',
    regex: /\b(10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[0-1])\.\d{1,3}\.\d{1,3})\b/g,
    maskGenerator: (match) => {
      const parts = match.split('.');
      if (parts[0] === '10') return '10.***';
      if (parts[0] === '192') return '192.168.***';
      return `${parts[0]}.${parts[1]}.***`;
    },
    reason: {
      fa: 'آدرس IP شبکه داخلی (RFC 1918) جهت پنهان‌سازی توپولوژی داخلی',
      en: 'RFC-1918 internal IP address masked to obscure private subnet topology',
    },
  },
  {
    type: 'internal_hostname',
    regex: /\b[a-zA-Z0-9_\-.]+\.(?:internal|corp|local|lan|cluster\.local)\b/gi,
    maskGenerator: () => '[internal-host.domain.redacted]',
    reason: {
      fa: 'نام دامنه و میزبان داخلی شبکه سازمانی',
      en: 'Corporate private DNS hostname inside cluster perimeter',
    },
  },
  {
    type: 'email_pii',
    regex: /\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b/g,
    maskGenerator: (match) => {
      const [local, domain] = match.split('@');
      return `${local.slice(0, 2)}***@${domain}`;
    },
    reason: {
      fa: 'آدرس ایمیل (اطلاعات هویتی قابل شناسایی - PII)',
      en: 'Email address (Personally Identifiable Information)',
    },
  },
  {
    type: 'customer_identifier',
    regex: /(?:user_id|customer_id|national_id|national_code)["':=\s]+([0-9a-fA-F-]{8,36})/gi,
    maskGenerator: () => 'customer_id="[REDACTED_USER_ID]"',
    reason: {
      fa: 'شناسه یکتای مشتری یا کد ملی',
      en: 'Unique customer identifier or personal identification code',
    },
  },
];

export function computeArtifactDigest(text: string): string {
  let hash = 2166136261;
  for (let i = 0; i < text.length; i++) {
    hash ^= text.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  const hex = (hash >>> 0).toString(16).padStart(8, '0');
  return `fnv1a-${hex}-${text.length}`;
}

export function sanitizeEvidence(rawText: string): SanitizationResult {
  let sanitized = String(rawText ?? '');
  const detectedEntities: DetectedSensitiveEntity[] = [];

  PATTERNS.forEach((pattern) => {
    pattern.regex.lastIndex = 0;
    const matches = sanitized.match(pattern.regex);

    if (matches && matches.length > 0) {
      matches.forEach((matchedStr, idx) => {
        const replacement = pattern.maskGenerator(matchedStr, idx);
        sanitized = sanitized.replace(matchedStr, replacement);

        detectedEntities.push({
          id: `ent-${pattern.type}-${detectedEntities.length + 1}`,
          type: pattern.type,
          matchedText: matchedStr.length > 30 ? `${matchedStr.slice(0, 15)}...${matchedStr.slice(-10)}` : matchedStr,
          maskedWith: replacement,
          reason: pattern.reason,
        });
      });
    }
  });

  return {
    originalText: rawText,
    sanitizedText: sanitized,
    detectedEntities,
    contentDigest: computeArtifactDigest(sanitized),
    sanitizedAt: new Date().toISOString(),
    isSanitized: true,
    disclaimer: {
      fa: 'این پیش‌نمایش به صورت دترمینستیک در حالت دمو پالایش شده است. پیش از اشتراک‌گذاری با متخصص بیرونی، بازبینی انسانی و تایید رسمی مدیر سازمان الزامی است.',
      en: 'This preview was deterministically masked in the demo sanitizer. Explicit human review and organization admin approval are required before external sharing.',
    },
  };
}

export function buildVersionedArtifact(
  incidentId: string,
  organizationId: string,
  rawSnapshot: string,
  previousVersion = 0,
  sharingScope: SanitizedArtifact['sharingScope'] = 'matched_experts'
): SanitizedArtifact {
  const result = sanitizeEvidence(rawSnapshot);
  const now = new Date();
  const expiresAt = new Date(now.getTime() + 72 * 60 * 60 * 1000).toISOString();
  return {
    id: `art-${incidentId}-v${previousVersion + 1}`,
    incidentId,
    organizationId,
    version: previousVersion + 1,
    contentDigest: result.contentDigest,
    rawSnapshot,
    sanitizedText: result.sanitizedText,
    detectedEntities: result.detectedEntities,
    approvalStatus: 'draft',
    dirtySinceApproval: false,
    sharingScope,
    expiresAt,
    updatedAt: now.toISOString(),
  };
}

export function applyManualRedactionEdit(
  artifact: SanitizedArtifact,
  editedText: string
): SanitizedArtifact {
  const reScanned = sanitizeEvidence(editedText);
  const wasApproved = artifact.approvalStatus === 'approved';
  return {
    ...artifact,
    version: artifact.version + 1,
    sanitizedText: editedText,
    contentDigest: computeArtifactDigest(editedText),
    detectedEntities: reScanned.detectedEntities,
    approvalStatus: wasApproved ? 'invalidated' : 'draft',
    dirtySinceApproval: wasApproved || artifact.dirtySinceApproval,
    approvedBy: undefined,
    approvedAt: undefined,
    updatedAt: new Date().toISOString(),
  };
}
