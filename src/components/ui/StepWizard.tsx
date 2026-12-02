/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React from 'react';
import { Check } from 'lucide-react';

interface StepItem {
  number: number;
  title: string;
  completed?: boolean;
}

interface StepWizardProps {
  steps: StepItem[];
  activeStep: number;
  onStepSelect?: (stepNumber: number) => void;
}

export const StepWizard: React.FC<StepWizardProps> = ({
  steps,
  activeStep,
  onStepSelect,
}) => {
  return (
    <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5">
      {steps.map((step) => {
        const isCurrent = step.number === activeStep;
        const isDone = !!step.completed || step.number < activeStep;
        return (
          <button
            key={step.number}
            type="button"
            onClick={onStepSelect ? () => onStepSelect(step.number) : undefined}
            className={`p-3 rounded-2xl border text-start transition flex flex-col gap-1.5 ${
              isCurrent
                ? 'bg-emerald-500/12 border-emerald-500 ring-1 ring-emerald-500'
                : isDone
                ? 'bg-[var(--bg-card)] border-emerald-500/40'
                : 'bg-[var(--bg-surface)] border-[var(--border-subtle)]'
            } ${onStepSelect ? 'cursor-pointer hover:border-emerald-500/70' : ''}`}
          >
            <div className="flex items-center justify-between">
              <span
                className={`w-6 h-6 rounded-lg text-[11px] font-mono font-bold flex items-center justify-center ${
                  isCurrent
                    ? 'bg-emerald-600 text-white'
                    : isDone
                    ? 'bg-emerald-500/20 text-emerald-700 dark:text-emerald-300'
                    : 'bg-[var(--bg-panel)] text-[var(--text-muted)]'
                }`}
              >
                {isDone && !isCurrent ? <Check className="w-3.5 h-3.5" /> : step.number}
              </span>
            </div>
            <span className="text-xs font-bold text-[var(--text-primary)] leading-snug">
              {step.title}
            </span>
          </button>
        );
      })}
    </div>
  );
};
