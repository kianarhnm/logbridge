/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import { BilingualText, CategoryHealthStatus, MonitoringModuleId } from '../types';

export interface CanonicalModuleMeta {
  id: MonitoringModuleId;
  order: number;
  title: BilingualText;
  shortTitle: BilingualText;
  subtitle: BilingualText;
  subLayers: { fa: string[]; en: string[] };
  iconName: string;
  defaultHealth: CategoryHealthStatus;
}

export const CANONICAL_MODULES: CanonicalModuleMeta[] = [
  {
    id: 'software',
    order: 1,
    title: { fa: 'ماژول نرم‌افزار (Software)', en: 'Software' },
    shortTitle: { fa: 'نرم‌افزار', en: 'Software' },
    subtitle: {
      fa: 'فرانت‌اند، بک‌اند، APIها، میکروسرویس‌ها، استثناهای کد و تاخیر درخواست‌ها',
      en: 'Frontend, backend services, APIs, microservices, exceptions, and request latency',
    },
    subLayers: {
      fa: ['کلاینت SPA / فرانت‌اند', 'درگاه API و بک‌اند', 'میکروسرویس‌ها و صف‌های پردازشی', 'ردگیری استثناها (Sentry/OTel)'],
      en: ['Frontend SPA', 'Backend & REST/gRPC APIs', 'Microservices & Workers', 'Exception Traces'],
    },
    iconName: 'Code2',
    defaultHealth: 'warning',
  },
  {
    id: 'infrastructure',
    order: 2,
    title: { fa: 'ماژول زیرساخت و سخت‌افزار (Infrastructure)', en: 'Infrastructure' },
    shortTitle: { fa: 'زیرساخت', en: 'Infrastructure' },
    subtitle: {
      fa: 'سرورها، سیستم‌عامل لینوکس، کانتینرها، نودهای ابری و لایه سخت‌افزار فیزیکی (CPU، دما، توان و سنسورها)',
      en: 'Servers, Linux OS, containers, cloud nodes, and physical hardware layer (CPU, thermals, PSU, sensors)',
    },
    subLayers: {
      fa: ['سیستم‌عامل لینوکس و کرنل', 'کانتینرها و خوشه‌های Kubernetes', 'پردازنده، حافظه و کلاود', 'زیرلایه سخت‌افزار فیزیکی (IPMI، دما، فن و پاور)'],
      en: ['Linux OS & Kernel', 'Containers & Kubernetes', 'Compute, Memory & Cloud', 'Physical Hardware Layer (IPMI, Thermals, Fans, PSU)'],
    },
    iconName: 'Server',
    defaultHealth: 'warning',
  },
  {
    id: 'database',
    order: 3,
    title: { fa: 'ماژول پایگاه داده (Database)', en: 'Database' },
    shortTitle: { fa: 'پایگاه داده', en: 'Database' },
    subtitle: {
      fa: 'پایگاه‌های داده رابطه‌ای و غیررابطه‌ای، کش، استخر اتصال، بن‌بست تراکنش‌ها و کوئری‌های کند',
      en: 'Relational/NoSQL engines, cache clusters, connection pools, lock contention, and slow queries',
    },
    subLayers: {
      fa: ['PostgreSQL / MySQL Primary & Replicas', 'استخر اتصال (PgBouncer / Pool)', 'کش Redis و صف پیام', 'تحلیل کوئری‌های کند و Deadlock'],
      en: ['PostgreSQL / MySQL Replicas', 'Connection Pools', 'Redis Cache Clusters', 'Slow Query & Lock Analysis'],
    },
    iconName: 'Database',
    defaultHealth: 'critical',
  },
  {
    id: 'network',
    order: 4,
    title: { fa: 'ماژول شبکه و ارتباطات (Network)', en: 'Network' },
    shortTitle: { fa: 'شبکه', en: 'Network' },
    subtitle: {
      fa: 'ترافیک ورودی و خروجی، DNS، مسیریابی، افت بسته، تاخیر شبکه و تمدید گواهی‌های TLS',
      en: 'Ingress/egress traffic, DNS resolution, routing, packet loss, RTT latency, and TLS termination',
    },
    subLayers: {
      fa: ['دروازه‌های مرزی و Load Balancer', 'رزولوشن DNS و BGP', 'گواهی‌های TLS / SSL', 'تاخیر شبکه و افت بسته'],
      en: ['Edge Gateways & Load Balancers', 'DNS & Routing', 'TLS Certificates', 'Packet Loss & RTT'],
    },
    iconName: 'Network',
    defaultHealth: 'healthy',
  },
  {
    id: 'security',
    order: 5,
    title: { fa: 'ماژول امنیت (Security)', en: 'Security' },
    shortTitle: { fa: 'امنیت', en: 'Security' },
    subtitle: {
      fa: 'رخدادهای احراز هویت، قوانین فایروال و WAF، نشت احتمالی کلیدها و ممیزی دسترسی‌ها',
      en: 'Authentication anomalies, WAF/firewall blocks, secret exposure alerts, and access audit posture',
    },
    subLayers: {
      fa: ['احراز هویت IAM و نشست‌های مشکوک', 'فایروال کاربردی (WAF) و نرخ محدودیت', 'تشخیص اسرار در تله‌متری', 'انطباق و ممیزی امنیتی'],
      en: ['IAM & Auth Anomalies', 'WAF & Firewall Rules', 'Secret Exposure Detection', 'Security Audit & Compliance'],
    },
    iconName: 'ShieldAlert',
    defaultHealth: 'warning',
  },
  {
    id: 'storage_backup',
    order: 6,
    title: { fa: 'ماژول ذخیره‌سازی و پشتیبان‌گیری (Storage & Backup)', en: 'Storage & Backup' },
    shortTitle: { fa: 'ذخیره‌سازی و بکاپ', en: 'Storage & Backup' },
    subtitle: {
      fa: 'ظرفیت دیسک‌ها، IOPS، سلامت SMART و آرایه‌های RAID، آرشیو WAL و راستی‌آزمایی بکاپ‌ها',
      en: 'Volume capacity, IOPS, NVMe/RAID SMART health, WAL archiving, and backup verification',
    },
    subLayers: {
      fa: ['فایل‌سیستم‌ها و ظرفیت دیسک', 'شاخص‌های SMART و RAID', 'پشتیبان‌گیری خودکار و WAL', 'تست بازیابی (Restore Drill)'],
      en: ['Filesystems & Capacity', 'SMART & RAID Telemetry', 'Automated Snapshots & WAL', 'Restore Verification'],
    },
    iconName: 'HardDrive',
    defaultHealth: 'healthy',
  },
];

export function getModuleMeta(id: MonitoringModuleId): CanonicalModuleMeta {
  return CANONICAL_MODULES.find((m) => m.id === id) || CANONICAL_MODULES[0];
}
