/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import { Expert, MonitoringModuleId, TechnicalCategory } from '../types';

export interface MatchScoreBreakdown {
  expert: Expert;
  overallScore: number;
  domainScore: number;
  skillsScore: number;
  ratingScore: number;
  availabilityScore: number;
  reasons: { fa: string; en: string }[];
  matchedSkills: string[];
}

export function calculateExpertMatch(
  expert: Expert,
  request: {
    moduleId?: MonitoringModuleId;
    technicalDomain: TechnicalCategory | string;
    requiredSkills: string[];
    budgetPreference?: string;
  }
): MatchScoreBreakdown {
  const reasons: { fa: string; en: string }[] = [];
  const matchedSkills: string[] = [];

  // 1. Domain / Module Match (max 40)
  const isDirectModuleMatch = request.moduleId
    ? expert.modules.includes(request.moduleId)
    : false;
  const isDirectDomainMatch = expert.domains.some(
    (d) => d.toLowerCase() === request.technicalDomain.toLowerCase()
  );

  let domainScore = 15;
  if (isDirectModuleMatch || isDirectDomainMatch) {
    domainScore = 40;
    reasons.push({
      fa: `تطابق مستقیم با حوزه تخصصی (${request.moduleId || request.technicalDomain})`,
      en: `Direct module/domain match (${request.moduleId || request.technicalDomain})`,
    });
  } else {
    reasons.push({
      fa: 'تجربه مرتبط بین‌دامنه‌ای',
      en: 'Cross-domain engineering overlap',
    });
  }

  // 2. Skills Match (max 30)
  let skillsScore = 20;
  if (request.requiredSkills && request.requiredSkills.length > 0) {
    let matchesCount = 0;
    request.requiredSkills.forEach((reqSkill) => {
      const hasSkill = expert.skills.some(
        (expSkill) =>
          expSkill.toLowerCase().includes(reqSkill.toLowerCase()) ||
          reqSkill.toLowerCase().includes(expSkill.toLowerCase())
      );
      if (hasSkill) {
        matchesCount++;
        matchedSkills.push(reqSkill);
      }
    });
    skillsScore = Math.round((matchesCount / request.requiredSkills.length) * 30);
    if (matchedSkills.length > 0) {
      reasons.push({
        fa: `مهارت‌های منطبق تاییدشده: ${matchedSkills.join(', ')}`,
        en: `Matched competencies: ${matchedSkills.join(', ')}`,
      });
    }
  }

  // 3. Rating & Completed Cases (max 15)
  const ratingNormalized = (expert.rating / 5) * 10;
  const experienceBonus = Math.min(5, (expert.completedCases / 10) * 5);
  const ratingScore = Math.round(ratingNormalized + experienceBonus);

  if (expert.rating >= 4.7) {
    reasons.push({
      fa: `امتیاز رضایت ${expert.rating}/5 در ${expert.completedCases} پرونده موفق`,
      en: `Satisfaction score ${expert.rating}/5 across ${expert.completedCases} resolved cases`,
    });
  }

  // 4. Availability (max 15)
  const availabilityScore = expert.availableNow ? 15 : 9;
  reasons.push({
    fa: expert.availableNow ? 'آماده پذیرش فوری تریاژ' : 'پاسخ‌گویی طبق برنامه زمان‌بندی',
    en: expert.availableNow ? 'Available immediately for case triage' : 'Standard scheduled availability',
  });

  const overallScore = Math.min(100, domainScore + skillsScore + ratingScore + availabilityScore);

  return {
    expert,
    overallScore,
    domainScore,
    skillsScore,
    ratingScore,
    availabilityScore,
    reasons,
    matchedSkills,
  };
}

export function rankExpertsForCase(
  experts: Expert[],
  request: {
    moduleId?: MonitoringModuleId;
    technicalDomain: TechnicalCategory | string;
    requiredSkills: string[];
    budgetPreference?: string;
  },
  onlyVerified = true
): MatchScoreBreakdown[] {
  const pool = onlyVerified
    ? experts.filter((e) => e.verificationStatus === 'verified')
    : experts;
  return pool
    .map((exp) => calculateExpertMatch(exp, request))
    .sort((a, b) => b.overallScore - a.overallScore);
}
