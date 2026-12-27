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
    regex: /\b(password|passwd|pwd|secret)(["':=\s]+)([^\s,;'"\]\}]+)/gi,
    maskGenerator: (match) => {
      const m = match.match(/^(password|passwd|pwd|secret)(["':=\s]+)/i);
      const key = m ? m[1] : 'password';
      const sep = m ? m[2] : '=';
      return `${key}${sep}[REDACTED_PASSWORD]`;
    },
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
    regex: /\b(user_id|customer_id|national_id|national_code)(["':=\s]+)([0-9a-fA-F-]{8,36})/gi,
    maskGenerator: (match) => {
      const m = match.match(/^(user_id|customer_id|national_id|national_code)(["':=\s]+)/i);
      const key = m ? m[1] : 'customer_id';
      const sep = m ? m[2] : '=';
      return `${key}${sep}[REDACTED_USER_ID]`;
    },
    reason: {
      fa: 'شناسه یکتای مشتری یا کد ملی',
      en: 'Unique customer identifier or personal identification code',
    },
  },
];

// FIPS 180-4 round constants
const SHA256_K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);

function rotr(value: number, bits: number): number {
  return (value >>> bits) | (value << (32 - bits));
}

function sha256Hex(text: string): string {
  const bytes = new TextEncoder().encode(text);
  const bitLen = bytes.length * 8;
  const totalLen = Math.ceil((bytes.length + 9) / 64) * 64;
  const padded = new Uint8Array(totalLen);
  padded.set(bytes);
  padded[bytes.length] = 0x80;
  const view = new DataView(padded.buffer);
  view.setUint32(totalLen - 8, Math.floor(bitLen / 0x100000000), false);
  view.setUint32(totalLen - 4, bitLen >>> 0, false);

  let h0 = 0x6a09e667;
  let h1 = 0xbb67ae85;
  let h2 = 0x3c6ef372;
  let h3 = 0xa54ff53a;
  let h4 = 0x510e527f;
  let h5 = 0x9b05688c;
  let h6 = 0x1f83d9ab;
  let h7 = 0x5be0cd19;

  const w = new Uint32Array(64);
  for (let offset = 0; offset < totalLen; offset += 64) {
    for (let i = 0; i < 16; i++) {
      w[i] = view.getUint32(offset + i * 4, false);
    }
    for (let i = 16; i < 64; i++) {
      const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }

    let a = h0;
    let b = h1;
    let c = h2;
    let d = h3;
    let e = h4;
    let f = h5;
    let g = h6;
    let h = h7;

    for (let i = 0; i < 64; i++) {
      const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
      const ch = (e & f) ^ (~e & g);
      const temp1 = (h + S1 + ch + SHA256_K[i] + w[i]) >>> 0;
      const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const temp2 = (S0 + maj) >>> 0;

      h = g;
      g = f;
      f = e;
      e = (d + temp1) >>> 0;
      d = c;
      c = b;
      b = a;
      a = (temp1 + temp2) >>> 0;
    }

    h0 = (h0 + a) >>> 0;
    h1 = (h1 + b) >>> 0;
    h2 = (h2 + c) >>> 0;
    h3 = (h3 + d) >>> 0;
    h4 = (h4 + e) >>> 0;
    h5 = (h5 + f) >>> 0;
    h6 = (h6 + g) >>> 0;
    h7 = (h7 + h) >>> 0;
  }

  return [h0, h1, h2, h3, h4, h5, h6, h7]
    .map((word) => word.toString(16).padStart(8, '0'))
    .join('');
}

function buildRedactedPreview(type: string, matchedStr: string, replacement: string): string {
  if (type === 'private_ip' || type === 'email_pii') {
    return replacement;
  }
  return `[${type.toUpperCase()} • ${matchedStr.length} chars redacted]`;
}

/**
 * Computes a synchronous FIPS 180-4 SHA-256 digest (`sha256-<64hex>`) over UTF-8 text.
 *
 * Contract:
 * - `sanitizeEvidence()` hashes `sanitizedText` (never raw logs) so integrity verification
 *   and edit-invalidation work without exposing unredacted credentials.
 * - `buildVersionedArtifact()` persists that same sanitized-artifact digest.
 * - `applyManualRedactionEdit()` recomputes the digest over the edited sanitized artifact text.
 * - Legacy historical `fnv1a-*` strings are preserved verbatim for backward compatibility when displayed.
 */
export function computeArtifactDigest(text: string): string {
  return `sha256-${sha256Hex(String(text ?? ''))}`;
}

/**
 * UI-only truncation helper for long SHA-256 digests.
 * Full 64-hex digests MUST remain intact in state, localStorage, and audit records.
 */
export function formatDigestForDisplay(digest: string, visibleHex = 12): string {
  if (!digest) return '';
  if (digest.startsWith('sha256-') && digest.length > 7 + visibleHex) {
    return `${digest.slice(0, 7 + visibleHex)}…`;
  }
  return digest;
}

export function sanitizeEvidence(rawText: string): SanitizationResult {
  let sanitized = String(rawText ?? '');
  const detectedEntities: DetectedSensitiveEntity[] = [];

  PATTERNS.forEach((pattern) => {
    const flags = pattern.regex.flags.includes('g') ? pattern.regex.flags : `${pattern.regex.flags}g`;
    const regex = new RegExp(pattern.regex.source, flags);
    let idx = 0;

    sanitized = sanitized.replace(regex, (matchedStr) => {
      const replacement = pattern.maskGenerator(matchedStr, idx);
      idx += 1;

      detectedEntities.push({
        id: `ent-${pattern.type}-${detectedEntities.length + 1}`,
        type: pattern.type,
        matchedText: buildRedactedPreview(pattern.type, matchedStr, replacement),
        maskedWith: replacement,
        reason: pattern.reason,
      });

      return replacement;
    });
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
