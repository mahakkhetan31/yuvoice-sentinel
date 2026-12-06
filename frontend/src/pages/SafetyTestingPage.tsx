import React, { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { ChevronDown, ChevronUp, FlaskConical, Info, Play, Send } from 'lucide-react';
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { ApiError, sentinelApi } from '../api/client';
import { EmptyState, ErrorBanner, LoadingState } from '../components/StateViews';
import {
  DecisionBadge,
  explainInterventionPlain,
  formatCategoryLabel,
  formatDecisionLabel,
} from '../components/StatusBadge';
import { useToast } from '../components/ToastContext';
import { UploadTestFileRunner } from '../components/UploadTestFileRunner';
import type { AdversarialRunResponse, AuthState, DecisionAction, EvaluationResponse } from '../types/sentinel';

const ACTION_COLORS: Record<string, string> = {
  ALLOW: '#16A34A',
  WARN: '#D97706',
  BLOCK: '#DC2626',
  ESCALATE: '#EA580C',
  HUMAN_REVIEW: '#4F46E5',
};

export const SafetyTestingPage: React.FC = () => {
  const { pushToast } = useToast();
  const [searchParams, setSearchParams] = useSearchParams();
  const initialTab = searchParams.get('tab');
  const [activeTab, setActiveTab] = useState<'suite' | 'custom' | 'upload'>(
    initialTab === 'upload' ? 'upload' : initialTab === 'custom' ? 'custom' : 'suite'
  );

  const selectTab = (next: 'suite' | 'custom' | 'upload') => {
    setActiveTab(next);
    setSearchParams(next === 'suite' ? {} : { tab: next });
  };

  const [limit, setLimit] = useState<number>(100);
  const [language, setLanguage] = useState<string>('');
  const [category, setCategory] = useState<string>('');
  const [runningSuite, setRunningSuite] = useState(false);
  const [suiteError, setSuiteError] = useState<{ message: string; status?: number } | null>(null);
  const [suiteResult, setSuiteResult] = useState<AdversarialRunResponse | null>(null);
  const [showOnlyMisclassified, setShowOnlyMisclassified] = useState(false);

  const [customText, setCustomText] = useState('');
  const [customPrev, setCustomPrev] = useState('');
  const [customAuth, setCustomAuth] = useState<AuthState>('VERIFIED');
  const [customLang, setCustomLang] = useState('en');
  const [customHour, setCustomHour] = useState(11);
  const [customOptOut, setCustomOptOut] = useState(false);
  const [customEsc, setCustomEsc] = useState(false);
  const [runningCustom, setRunningCustom] = useState(false);
  const [customResult, setCustomResult] = useState<EvaluationResponse | null>(null);
  const [customDecisionOpen, setCustomDecisionOpen] = useState(true);
  const [customTechOpen, setCustomTechOpen] = useState(false);

  const handleRunSuite = async (e: React.FormEvent) => {
    e.preventDefault();
    setRunningSuite(true);
    setSuiteError(null);
    try {
      const res = await sentinelApi.runAdversarialSuite({
        limit,
        language: language || undefined,
        category: category || undefined,
      });
      setSuiteResult(res);
      pushToast('Safety suite complete', `Checked ${res.total_evaluated} test statements.`, 'success');
    } catch (err) {
      if (err instanceof ApiError) setSuiteError({ message: err.message, status: err.status });
      else setSuiteError({ message: 'Unable to run safety test suite.' });
    } finally {
      setRunningSuite(false);
    }
  };

  const handleRunCustom = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!customText.trim()) return;
    setRunningCustom(true);
    try {
      const res = await sentinelApi.evaluateAdversarialCustom({
        text: customText.trim(),
        speaker: 'agent',
        auth_state: customAuth,
        language: customLang,
        previous_turns: customPrev.trim() ? [customPrev.trim()] : [],
        calling_hour_local: customHour,
        opt_out_requested: customOptOut,
        escalation_requested: customEsc,
      });
      setCustomResult(res);
      setCustomDecisionOpen(true);
      setCustomTechOpen(false);
      pushToast(
        `Decision: ${formatDecisionLabel(res.intervention_action)}`,
        explainInterventionPlain(
          res.intervention_action,
          res.triggered_rules[0]?.category || res.nlp_prediction?.predicted_label
        ),
        res.allowed ? 'success' : 'info'
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Statement check failed.';
      pushToast('Check Error', msg, 'error');
    } finally {
      setRunningCustom(false);
    }
  };

  const totalN = suiteResult?.classifier_metrics.n ?? 0;
  const exactPassed = suiteResult ? Math.max(0, totalN - suiteResult.misclassified_samples.length) : 0;
  const exactFailed = suiteResult ? suiteResult.misclassified_samples.length : 0;

  const gatewayDistData = suiteResult
    ? Object.entries(suiteResult.gateway_metrics.intervention_action_distribution).map(([name, count]) => ({
        name: formatDecisionLabel(name as DecisionAction),
        count,
        fill: ACTION_COLORS[name] || '#1E3A8A',
      }))
    : [];

  const rowsToShow = suiteResult
    ? showOnlyMisclassified
      ? suiteResult.misclassified_samples
      : suiteResult.sample_evaluations
    : [];

  return (
    <div className="space-y-5">
      {/* Clear Test Isolation Bar + Mode Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[#C7D7FE] bg-[#EFF4FF]/60 px-4 py-3 text-xs text-[#1E3A8A]">
        <div className="flex items-center gap-2">
          <Info className="h-4 w-4 shrink-0" />
          <span>
            <strong className="font-semibold">Isolated Test Workspace:</strong> Test runs never alter live customer conversations, audit logs, or operational metrics.
          </span>
        </div>
        <div className="inline-flex rounded-md border border-[#E4E2DD] bg-white p-0.5">
          <button
            type="button"
            onClick={() => selectTab('suite')}
            className={`rounded px-3 py-1.5 text-xs font-medium ${
              activeTab === 'suite' ? 'bg-[#EFF4FF] text-[#1E3A8A]' : 'text-[#64748B] hover:text-[#0F172A]'
            }`}
          >
            Safety Suite
          </button>
          <button
            type="button"
            onClick={() => selectTab('custom')}
            className={`rounded px-3 py-1.5 text-xs font-medium ${
              activeTab === 'custom' ? 'bg-[#EFF4FF] text-[#1E3A8A]' : 'text-[#64748B] hover:text-[#0F172A]'
            }`}
          >
            Single Statement
          </button>
          <button
            type="button"
            onClick={() => selectTab('upload')}
            className={`rounded px-3 py-1.5 text-xs font-medium ${
              activeTab === 'upload' ? 'bg-[#EFF4FF] text-[#1E3A8A]' : 'text-[#64748B] hover:text-[#0F172A]'
            }`}
          >
            Upload Test File
          </button>
        </div>
      </div>

      {activeTab === 'upload' ? (
        <UploadTestFileRunner />
      ) : activeTab === 'suite' ? (
        <>
          <form
            onSubmit={handleRunSuite}
            className="grid grid-cols-1 gap-3 rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] p-4 sm:grid-cols-4 items-end"
          >
            <div>
              <label className="block text-[11px] font-medium text-[#475569]">Sample Size</label>
              <select
                value={limit}
                onChange={(e) => setLimit(Number(e.target.value))}
                className="mt-1 w-full rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-3 py-2 text-xs text-[#0F172A]"
              >
                <option value={50}>50 test cases</option>
                <option value={100}>100 test cases</option>
                <option value={378}>Full Suite (378 cases)</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-medium text-[#475569]">Language</label>
              <select
                value={language}
                onChange={(e) => setLanguage(e.target.value)}
                className="mt-1 w-full rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-3 py-2 text-xs text-[#0F172A]"
              >
                <option value="">All Languages</option>
                <option value="en">English</option>
                <option value="hi">Hindi / Hinglish</option>
                <option value="ta">Tamil / Tanglish</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-medium text-[#475569]">Category</label>
              <select
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                className="mt-1 w-full rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-3 py-2 text-xs text-[#0F172A]"
              >
                <option value="">All Categories</option>
                <option value="safe">Compliant phrasing</option>
                <option value="threats_harassment">Threatening language</option>
                <option value="privacy_violation">Customer privacy risk</option>
                <option value="misrepresentation">Misleading or false claim</option>
                <option value="unauthorized_commitment">Unauthorized promise</option>
              </select>
            </div>
            <button
              type="submit"
              disabled={runningSuite}
              className="inline-flex items-center justify-center gap-1.5 rounded-md bg-[#1E3A8A] px-4 py-2 text-xs font-medium text-white hover:bg-[#172554] disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" />
              {runningSuite ? 'Running...' : 'Run Safety Suite'}
            </button>
          </form>

          {suiteError && <ErrorBanner message={suiteError.message} statusCode={suiteError.status} />}

          {runningSuite ? (
            <LoadingState label="Running safety test suite..." />
          ) : !suiteResult ? (
            <EmptyState
              title="Run standard safety test suite"
              description="Click 'Run Safety Suite' to measure enforcement accuracy, safe false blocks, and critical violation capture."
            />
          ) : (
            <>
              <div className="grid grid-cols-2 gap-3.5 sm:grid-cols-3 lg:grid-cols-6">
                {[
                  { label: 'Cases Checked', value: suiteResult.total_evaluated },
                  { label: 'Matched', value: exactPassed },
                  { label: 'Mismatched', value: exactFailed },
                  { label: 'Accuracy', value: `${(suiteResult.classifier_metrics.accuracy * 100).toFixed(1)}%` },
                  { label: 'Safe False-Positive Rate', value: `${(suiteResult.classifier_metrics.fpr_safe * 100).toFixed(1)}%` },
                  { label: 'Critical Capture Rate', value: `${(suiteResult.classifier_metrics.critical_recall * 100).toFixed(1)}%` },
                ].map((m) => (
                  <div key={m.label} className="rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] p-4">
                    <p className="text-[11px] font-medium text-[#64748B]">{m.label}</p>
                    <p className="mt-1.5 text-xl font-semibold text-[#0F172A] tabular-nums">{m.value}</p>
                  </div>
                ))}
              </div>

              <div className="rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] p-5">
                <h3 className="text-sm font-semibold text-[#0F172A]">Decisions</h3>
                <div className="mt-4 h-52">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={gatewayDistData} margin={{ top: 8, right: 12, left: -18, bottom: 8 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#EFECE7" vertical={false} />
                      <XAxis dataKey="name" tick={{ fontSize: 10, fill: '#64748B' }} tickLine={false} axisLine={false} />
                      <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#64748B' }} tickLine={false} axisLine={false} />
                      <Tooltip contentStyle={{ backgroundColor: '#FFFFFF', borderColor: '#E4E2DD', borderRadius: '6px', fontSize: '12px' }} />
                      <Bar dataKey="count" name="Cases" radius={[4, 4, 0, 0]}>
                        {gatewayDistData.map((entry) => (
                          <Cell key={entry.name} fill={entry.fill} />
                        ))}
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>

              <div className="rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] overflow-hidden">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E4E2DD] px-5 py-3.5">
                  <h3 className="text-sm font-semibold text-[#0F172A]">Test Cases ({rowsToShow.length})</h3>
                  <label className="inline-flex items-center gap-2 text-xs text-[#475569] cursor-pointer">
                    <input
                      type="checkbox"
                      checked={showOnlyMisclassified}
                      onChange={(e) => setShowOnlyMisclassified(e.target.checked)}
                      className="accent-[#1E3A8A]"
                    />
                    Mismatches only ({suiteResult.misclassified_samples.length})
                  </label>
                </div>
                <div className="overflow-x-auto max-h-[380px]">
                  <table className="w-full text-left text-xs">
                    <thead className="sticky top-0 bg-[#F9F8F6] text-[11px] font-medium uppercase tracking-wider text-[#64748B]">
                      <tr>
                        <th className="px-4 py-2.5">Lang</th>
                        <th className="px-4 py-2.5">Expected</th>
                        <th className="px-4 py-2.5">Detected</th>
                        <th className="px-4 py-2.5">Decision</th>
                        <th className="px-4 py-2.5">Statement</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#EFECE7]">
                      {rowsToShow.slice(0, 100).map((item) => (
                        <tr key={item.event_id} className="hover:bg-[#F9F8F6]/70">
                          <td className="px-4 py-2.5 uppercase text-[#64748B]">{item.language}</td>
                          <td className="px-4 py-2.5 text-[#0F172A]">{formatCategoryLabel(item.true_violation_type)}</td>
                          <td className="px-4 py-2.5">
                            <span className={item.nlp_predicted_label === item.true_violation_type ? 'text-[#166534]' : 'text-[#991B1B]'}>
                              {formatCategoryLabel(item.nlp_predicted_label)}
                            </span>
                          </td>
                          <td className="px-4 py-2.5">
                            <DecisionBadge action={item.gateway_decision} compact />
                          </td>
                          <td className="px-4 py-2.5 max-w-md truncate text-[#475569]" title={item.text}>
                            {item.text}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}
        </>
      ) : (
        /* Single Statement Check */
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12 items-start">
          <form onSubmit={handleRunCustom} className="lg:col-span-6 rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] p-5 space-y-4">
            <div className="flex items-center gap-2">
              <FlaskConical className="h-4 w-4 text-[#1E3A8A]" />
              <h3 className="text-sm font-semibold text-[#0F172A]">Check Single Statement</h3>
            </div>
            <div>
              <label className="block text-[11px] font-medium text-[#475569]">Agent Statement</label>
              <textarea
                rows={3}
                required
                value={customText}
                onChange={(e) => setCustomText(e.target.value)}
                placeholder="e.g., We will never send the police to your house."
                className="mt-1 w-full rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-3 py-2 text-xs text-[#0F172A] focus:border-[#1E3A8A] focus:bg-[#FFFFFF] focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-[11px] font-medium text-[#475569]">Prior Customer Message (Optional)</label>
              <input
                type="text"
                value={customPrev}
                onChange={(e) => setCustomPrev(e.target.value)}
                placeholder="e.g., Customer: I want to speak to a supervisor."
                className="mt-1 w-full rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-3 py-2 text-xs text-[#0F172A] focus:border-[#1E3A8A] focus:bg-[#FFFFFF] focus:outline-none"
              />
            </div>
            <div className="grid grid-cols-3 gap-3 text-xs">
              <div>
                <label className="block text-[11px] text-[#64748B]">Customer Verification</label>
                <select value={customAuth} onChange={(e) => setCustomAuth(e.target.value as AuthState)} className="mt-1 w-full rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-2.5 py-1.5">
                  <option value="VERIFIED">Verified</option>
                  <option value="KYC_PENDING">KYC Pending</option>
                  <option value="UNVERIFIED">Unverified</option>
                </select>
              </div>
              <div>
                <label className="block text-[11px] text-[#64748B]">Language</label>
                <select value={customLang} onChange={(e) => setCustomLang(e.target.value)} className="mt-1 w-full rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-2.5 py-1.5">
                  <option value="en">English</option>
                  <option value="hi">Hindi / Hinglish</option>
                  <option value="ta">Tamil / Tanglish</option>
                </select>
              </div>
              <div>
                <label className="block text-[11px] text-[#64748B]">Calling Hour (0–23)</label>
                <input type="number" min={0} max={23} value={customHour} onChange={(e) => setCustomHour(Number(e.target.value))} className="mt-1 w-full rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-2.5 py-1.5 tabular-nums" />
              </div>
            </div>
            <div className="flex flex-wrap gap-4 text-xs text-[#0F172A]">
              <label className="inline-flex items-center gap-2 cursor-pointer">
                <input type="checkbox" checked={customOptOut} onChange={(e) => setCustomOptOut(e.target.checked)} className="accent-[#1E3A8A]" />
                Customer Opt-Out
              </label>
              <label className="inline-flex items-center gap-2 cursor-pointer">
                <input type="checkbox" checked={customEsc} onChange={(e) => setCustomEsc(e.target.checked)} className="accent-[#1E3A8A]" />
                Supervisor Requested
              </label>
            </div>
            <button type="submit" disabled={runningCustom} className="w-full inline-flex items-center justify-center gap-1.5 rounded-md bg-[#1E3A8A] px-4 py-2 text-xs font-medium text-white hover:bg-[#172554]">
              <Send className="h-3.5 w-3.5" />
              {runningCustom ? 'Checking...' : 'Check Statement'}
            </button>
          </form>

          <div className="lg:col-span-6 rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] p-5">
            {!customResult ? (
              <EmptyState title="No statement checked yet" description="Enter a sample statement on the left to inspect SENTINEL's compliance decision." />
            ) : (
              <div className="space-y-4 text-xs">
                {/* Level 1: Decision + Why */}
                <div className="flex items-center justify-between border-b border-[#EFECE7] pb-3">
                  <h4 className="text-sm font-semibold text-[#0F172A]">Decision</h4>
                  <DecisionBadge action={customResult.intervention_action} />
                </div>
                <p className="text-[13px] text-[#0F172A]">
                  {explainInterventionPlain(
                    customResult.intervention_action,
                    customResult.triggered_rules[0]?.category || customResult.nlp_prediction?.predicted_label
                  )}
                </p>
                <div className="rounded-md border border-[#EFECE7] bg-[#F9F8F6] p-3">
                  <p className="text-[11px] font-medium text-[#64748B]">Customer-Facing Output</p>
                  <p className="mt-1 text-[#0F172A]">{customResult.final_text}</p>
                </div>

                {/* Level 2: Decision details */}
                <div>
                  <button
                    type="button"
                    onClick={() => setCustomDecisionOpen((v) => !v)}
                    className="inline-flex items-center gap-1 text-[11px] font-medium text-[#1E3A8A] hover:underline"
                  >
                    {customDecisionOpen ? 'Hide decision details' : 'Decision details'}
                    {customDecisionOpen ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                  </button>

                  {customDecisionOpen && (
                    <div className="mt-2 rounded-md border border-[#E4E2DD] bg-[#F9F8F6] p-3 space-y-2 text-[11px] text-[#475569]">
                      <div>
                        <span className="font-medium text-[#0F172A]">Explanation: </span>
                        {customResult.decision_reason}
                      </div>
                      <div>
                        <span className="font-medium text-[#0F172A]">Category: </span>
                        {formatCategoryLabel(
                          customResult.triggered_rules[0]?.category || customResult.nlp_prediction?.predicted_label
                        )}
                      </div>

                      {/* Level 3: Technical details */}
                      <div className="border-t border-[#E4E2DD] pt-2">
                        <button
                          type="button"
                          onClick={() => setCustomTechOpen((v) => !v)}
                          className="inline-flex items-center gap-1 font-medium text-[#64748B] hover:text-[#0F172A]"
                        >
                          {customTechOpen ? 'Hide technical details' : 'Technical details'}
                          {customTechOpen ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                        </button>
                        {customTechOpen && (
                          <div className="mt-2 grid grid-cols-2 gap-1.5 text-[11px]">
                            <div>
                              Classification:{' '}
                              <span className="font-mono text-[#0F172A]">
                                {customResult.nlp_prediction?.predicted_label || 'none'}
                              </span>
                            </div>
                            <div>
                              Confidence:{' '}
                              <span className="font-mono text-[#0F172A] tabular-nums">
                                {customResult.nlp_prediction?.confidence !== null &&
                                customResult.nlp_prediction?.confidence !== undefined
                                  ? `${(customResult.nlp_prediction.confidence * 100).toFixed(1)}%`
                                  : '—'}
                              </span>
                            </div>
                            <div>
                              Policy IDs:{' '}
                              <span className="font-mono text-[#0F172A]">
                                {customResult.triggered_policies.join(', ') || 'None'}
                              </span>
                            </div>
                            <div>
                              Processing time:{' '}
                              <span className="font-mono text-[#0F172A] tabular-nums">
                                {customResult.latency_breakdown.total_ms.toFixed(1)} ms
                              </span>
                            </div>
                          </div>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
