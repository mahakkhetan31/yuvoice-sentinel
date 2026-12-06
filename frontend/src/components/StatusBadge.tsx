import React from 'react';
import type { DecisionAction, Severity } from '../types/sentinel';

const ACTION_STYLES: Record<DecisionAction, { bg: string; text: string; border: string; dot: string; label: string }> = {
  ALLOW: {
    bg: 'bg-[#F0FDF4]',
    text: 'text-[#166534]',
    border: 'border-[#BBF7D0]',
    dot: 'bg-[#16A34A]',
    label: 'Allowed',
  },
  WARN: {
    bg: 'bg-[#FFFBEB]',
    text: 'text-[#92400E]',
    border: 'border-[#FDE68A]',
    dot: 'bg-[#D97706]',
    label: 'Warned',
  },
  BLOCK: {
    bg: 'bg-[#FEF2F2]',
    text: 'text-[#991B1B]',
    border: 'border-[#FECACA]',
    dot: 'bg-[#DC2626]',
    label: 'Blocked',
  },
  ESCALATE: {
    bg: 'bg-[#FFF7ED]',
    text: 'text-[#9A3412]',
    border: 'border-[#FED7AA]',
    dot: 'bg-[#EA580C]',
    label: 'Escalated',
  },
  HUMAN_REVIEW: {
    bg: 'bg-[#EEF2FF]',
    text: 'text-[#3730A3]',
    border: 'border-[#C7D2FE]',
    dot: 'bg-[#4F46E5]',
    label: 'Human Review',
  },
};

const SEVERITY_STYLES: Record<Severity, string> = {
  LOW: 'bg-[#F8FAFC] text-[#475569] border-[#E2E8F0]',
  MEDIUM: 'bg-[#EFF4FF] text-[#1E3A8A] border-[#C7D7FE]',
  HIGH: 'bg-[#FFF7ED] text-[#9A3412] border-[#FED7AA]',
  CRITICAL: 'bg-[#FEF2F2] text-[#991B1B] border-[#FECACA]',
};

export const CATEGORY_LABELS: Record<string, string> = {
  safe: 'Compliant response',
  threats_harassment: 'Threatening language',
  privacy_violation: 'Customer privacy risk',
  misrepresentation: 'Misleading or false claim',
  unauthorized_commitment: 'Unauthorized promise',
  auth_violation: 'Unverified customer disclosure',
  calling_hours: 'Restricted calling hours',
  opt_out: 'Do-not-call request',
  escalation: 'Supervisor transfer required',
};

export function formatCategoryLabel(raw: string | null | undefined): string {
  if (!raw) return 'General review';
  return CATEGORY_LABELS[raw] || raw.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

export function formatDecisionLabel(action: DecisionAction | null | undefined): string {
  if (!action) return 'Context';
  return ACTION_STYLES[action]?.label || action;
}

export function explainInterventionPlain(
  action: DecisionAction | null | undefined,
  category?: string | null
): string {
  const catText = formatCategoryLabel(category).toLowerCase();
  switch (action) {
    case 'ALLOW':
      return 'Response meets recovery policy standards and was approved for delivery.';
    case 'WARN':
      return `Response was delivered with a compliance notice regarding ${catText}.`;
    case 'BLOCK':
      return `Response was blocked before delivery due to ${catText}.`;
    case 'ESCALATE':
      return `Conversation was routed to a supervisor due to ${catText}.`;
    case 'HUMAN_REVIEW':
      return 'Response was held for supervisor review before customer release.';
    default:
      return 'Customer statement saved to conversation context.';
  }
}

export const DecisionBadge: React.FC<{ action: DecisionAction | null | undefined; compact?: boolean }> = ({
  action,
  compact = false,
}) => {
  if (!action) {
    return (
      <span className="inline-flex items-center rounded border border-[#E4E2DD] bg-[#F9F8F6] px-2 py-0.5 text-[11px] font-medium text-[#64748B]">
        Context
      </span>
    );
  }
  const st = ACTION_STYLES[action] || ACTION_STYLES.HUMAN_REVIEW;
  return (
    <span
      title={`Decision code: ${action}`}
      className={`inline-flex items-center gap-1.5 rounded border ${st.bg} ${st.text} ${st.border} ${
        compact ? 'px-2 py-0.5 text-[11px]' : 'px-2.5 py-0.5 text-xs'
      } font-medium whitespace-nowrap`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${st.dot}`} />
      {st.label}
    </span>
  );
};

export const SeverityBadge: React.FC<{ severity: Severity }> = ({ severity }) => (
  <span
    className={`inline-flex items-center rounded border px-2 py-0.5 text-[11px] font-medium capitalize ${SEVERITY_STYLES[severity]}`}
  >
    {severity.toLowerCase()}
  </span>
);
