import React from 'react';
import { ArrowRight, CheckCircle2, FileText, Lock, ShieldCheck, SlidersHorizontal, UserCheck } from 'lucide-react';

const STEPS = [
  {
    step: '1',
    title: 'Agent Drafts Reply',
    desc: 'Voice agent produces a candidate response; customer turns update session context only.',
    icon: FileText,
    tint: 'bg-[#EDF3F9] text-[#456791]',
  },
  {
    step: '2',
    title: 'Context Checked',
    desc: 'Auth status, opt-out preference, escalation requests, and prior turns are verified.',
    icon: UserCheck,
    tint: 'bg-[#EDF3F9] text-[#456791]',
  },
  {
    step: '3',
    title: 'Policies Evaluated',
    desc: 'Mandatory compliance rules always take precedence over semantic risk checks.',
    icon: Lock,
    tint: 'bg-[#EDF5EF] text-[#3B6E52]',
  },
  {
    step: '4',
    title: 'Decision Made',
    desc: 'Engine resolves ALLOW, WARN, BLOCK, ESCALATE, or HUMAN_REVIEW.',
    icon: SlidersHorizontal,
    tint: 'bg-[#F3F0FA] text-[#5D4C8A]',
  },
  {
    step: '5',
    title: 'Gateway Enforces',
    desc: 'Unsafe replies are withheld or escalated before audio reaches the customer.',
    icon: ShieldCheck,
    tint: 'bg-[#EDF5EF] text-[#3B6E52]',
  },
  {
    step: '6',
    title: 'Audit Recorded',
    desc: 'Redacted decision, versions, and policy findings are appended immutably.',
    icon: CheckCircle2,
    tint: 'bg-[#EDF5EF] text-[#3B6E52]',
  },
];

export const SafetyFlowDiagram: React.FC = () => {
  return (
    <div className="rounded-xl border border-[#E8EBE8] bg-[#FFFFFF] p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-wider text-[#78818C]">
            Runtime Enforcement Architecture
          </p>
          <h2 className="mt-0.5 text-sm font-semibold text-[#252B33]">
            How SENTINEL Protects Every Collection Call
          </h2>
        </div>
        <span className="rounded-md border border-[#E8EBE8] bg-[#F7F8F6] px-2.5 py-1 text-[11px] font-medium text-[#78818C]">
          Deterministic rules always override NLP signals
        </span>
      </div>

      <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-6">
        {STEPS.map((item, idx) => {
          const Icon = item.icon;
          return (
            <div
              key={item.step}
              className="relative flex flex-col rounded-lg border border-[#E8EBE8] bg-[#F7F8F6]/60 p-3.5"
            >
              <div className="flex items-center justify-between">
                <span className={`inline-flex h-7 w-7 items-center justify-center rounded-md ${item.tint}`}>
                  <Icon className="h-4 w-4" />
                </span>
                <span className="text-[11px] font-semibold text-[#78818C]">Step {item.step}</span>
              </div>
              <h3 className="mt-2.5 text-xs font-semibold text-[#252B33]">{item.title}</h3>
              <p className="mt-1 text-[11px] leading-relaxed text-[#78818C]">{item.desc}</p>
              {idx < STEPS.length - 1 && (
                <ArrowRight className="hidden lg:block absolute -right-2.5 top-1/2 -translate-y-1/2 h-4 w-4 text-[#B7C0C8] bg-[#FFFFFF] rounded-full" />
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
};
