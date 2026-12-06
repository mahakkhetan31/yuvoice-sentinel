import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { ArrowUpDown, BarChart3, ChevronDown, ChevronRight, RefreshCw, ScrollText, Search } from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { ApiError, sentinelApi } from '../api/client';
import { EmptyState, ErrorBanner, LoadingState } from '../components/StateViews';
import {
  DecisionBadge,
  explainInterventionPlain,
  formatCategoryLabel,
  formatDecisionLabel,
} from '../components/StatusBadge';
import type { AnalyticsSummaryOut, AuditLogOut, DecisionAction } from '../types/sentinel';

const PIE_COLORS: Record<string, string> = {
  ALLOW: '#16A34A',
  WARN: '#D97706',
  BLOCK: '#DC2626',
  ESCALATE: '#EA580C',
  HUMAN_REVIEW: '#4F46E5',
};

const LANG_COLORS = ['#1E3A8A', '#0F766E', '#4F46E5', '#D97706'];
const PAGE_SIZE = 25;

export const InsightsAuditPage: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();
  const initialTab = searchParams.get('tab') === 'audit' ? 'audit' : 'analytics';
  const [tab, setTab] = useState<'analytics' | 'audit'>(initialTab);

  // Analytics state
  const [summary, setSummary] = useState<AnalyticsSummaryOut | null>(null);
  const [trendAudits, setTrendAudits] = useState<AuditLogOut[]>([]);
  const [loadingAnalytics, setLoadingAnalytics] = useState(true);

  // Audit table state
  const [logs, setLogs] = useState<AuditLogOut[]>([]);
  const [callIdFilter, setCallIdFilter] = useState('');
  const [actionFilter, setActionFilter] = useState<DecisionAction | ''>(
    (searchParams.get('action') as DecisionAction | '') || ''
  );
  const [searchQuery, setSearchQuery] = useState('');
  const [sortAsc, setSortAsc] = useState(false);
  const [offset, setOffset] = useState(0);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [techExpanded, setTechExpanded] = useState<Record<string, boolean>>({});
  const [loadingAudit, setLoadingAudit] = useState(true);

  const [error, setError] = useState<{ message: string; status?: number } | null>(null);

  const switchTab = (next: 'analytics' | 'audit') => {
    setTab(next);
    setSearchParams(next === 'audit' ? { tab: 'audit' } : { tab: 'analytics' });
  };

  const loadAnalytics = useCallback(async () => {
    setLoadingAnalytics(true);
    setError(null);
    try {
      const [sumRes, audRes] = await Promise.all([
        sentinelApi.getAnalyticsSummary(),
        sentinelApi.listAuditLogs({ limit: 300 }),
      ]);
      setSummary(sumRes);
      setTrendAudits(audRes);
    } catch (err) {
      if (err instanceof ApiError) setError({ message: err.message, status: err.status });
      else setError({ message: 'Unable to load compliance analytics.' });
    } finally {
      setLoadingAnalytics(false);
    }
  }, []);

  const loadAudit = useCallback(async () => {
    setLoadingAudit(true);
    setError(null);
    try {
      const data = await sentinelApi.listAuditLogs({
        call_id: callIdFilter.trim() || undefined,
        intervention_action: actionFilter || undefined,
        limit: PAGE_SIZE,
        offset,
      });
      setLogs(data);
    } catch (err) {
      if (err instanceof ApiError) setError({ message: err.message, status: err.status });
      else setError({ message: 'Unable to load audit records.' });
    } finally {
      setLoadingAudit(false);
    }
  }, [actionFilter, callIdFilter, offset]);

  useEffect(() => {
    if (tab === 'analytics') loadAnalytics();
    else loadAudit();
  }, [tab, loadAnalytics, loadAudit]);

  const interventionData = useMemo(() => {
    if (!summary) return [];
    return Object.entries(summary.decision_breakdown).map(([name, value]) => ({
      name: formatDecisionLabel(name as DecisionAction),
      value,
      color: PIE_COLORS[name] || '#1E3A8A',
    }));
  }, [summary]);

  const categoryData = useMemo(() => {
    if (!summary) return [];
    return Object.entries(summary.violation_category_breakdown)
      .map(([cat, count]) => ({
        name: formatCategoryLabel(cat),
        count,
      }))
      .sort((a, b) => b.count - a.count);
  }, [summary]);

  const languageData = useMemo(() => {
    if (!summary) return [];
    return Object.entries(summary.language_breakdown).map(([lang, count], idx) => ({
      language: lang.toUpperCase(),
      count,
      fill: LANG_COLORS[idx % LANG_COLORS.length],
    }));
  }, [summary]);

  const trendData = useMemo(() => {
    if (!trendAudits.length) return [];
    const buckets = new Map<string, { label: string; allowed: number; intervened: number; sortKey: number }>();
    for (const a of trendAudits) {
      const d = new Date(a.timestamp);
      if (Number.isNaN(d.getTime())) continue;
      const key = `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}-${d.getHours()}`;
      const label = d.toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit' });
      const b = buckets.get(key) || { label, allowed: 0, intervened: 0, sortKey: d.getTime() };
      if (a.intervention_action === 'ALLOW') b.allowed += 1;
      else b.intervened += 1;
      buckets.set(key, b);
    }
    return Array.from(buckets.values()).sort((a, b) => a.sortKey - b.sortKey);
  }, [trendAudits]);

  const displayedLogs = useMemo(() => {
    let rows = [...logs];
    if (searchQuery.trim()) {
      const q = searchQuery.trim().toLowerCase();
      rows = rows.filter(
        (r) =>
          r.call_id.toLowerCase().includes(q) ||
          r.decision_id.toLowerCase().includes(q) ||
          r.candidate_response.toLowerCase().includes(q)
      );
    }
    rows.sort((a, b) => {
      const cmp = new Date(a.timestamp).getTime() - new Date(b.timestamp).getTime();
      return sortAsc ? cmp : -cmp;
    });
    return rows;
  }, [logs, searchQuery, sortAsc]);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-[13px] text-[#475569]">
          Track decision trends, violation categories, language coverage, and permanent audit records.
        </p>
        <div className="flex items-center gap-2">
          <div className="inline-flex rounded-md border border-[#E4E2DD] bg-[#FFFFFF] p-0.5">
            <button
              type="button"
              onClick={() => switchTab('analytics')}
              className={`inline-flex items-center gap-1.5 rounded px-3 py-1.5 text-xs font-medium ${
                tab === 'analytics' ? 'bg-[#EFF4FF] text-[#1E3A8A]' : 'text-[#64748B] hover:text-[#0F172A]'
              }`}
            >
              <BarChart3 className="h-3.5 w-3.5" />
              Analytics
            </button>
            <button
              type="button"
              onClick={() => switchTab('audit')}
              className={`inline-flex items-center gap-1.5 rounded px-3 py-1.5 text-xs font-medium ${
                tab === 'audit' ? 'bg-[#EFF4FF] text-[#1E3A8A]' : 'text-[#64748B] hover:text-[#0F172A]'
              }`}
            >
              <ScrollText className="h-3.5 w-3.5" />
              Audit History
            </button>
          </div>
          <button
            type="button"
            onClick={() => (tab === 'analytics' ? loadAnalytics() : loadAudit())}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#E4E2DD] bg-[#FFFFFF] px-2.5 py-2 text-xs font-medium text-[#0F172A] hover:bg-[#F9F8F6]"
            aria-label="Refresh insights"
          >
            <RefreshCw className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {error && (
        <ErrorBanner
          message={error.message}
          statusCode={error.status}
          onRetry={tab === 'analytics' ? loadAnalytics : loadAudit}
        />
      )}

      {tab === 'analytics' ? (
        loadingAnalytics ? (
          <LoadingState label="Loading compliance analytics..." />
        ) : !summary || summary.total_evaluations === 0 ? (
          <EmptyState
            title="No analytics available yet"
            description="Charts populate once collection conversations are checked."
          />
        ) : (
          <div className="space-y-5">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <div className="rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] p-4">
                <p className="text-xs font-medium text-[#64748B]">Blocked Rate</p>
                <p className="mt-1 text-2xl font-semibold text-[#991B1B] tabular-nums">
                  {((summary.blocked_responses / summary.total_evaluations) * 100).toFixed(1)}%
                </p>
                <p className="mt-0.5 text-[11px] text-[#64748B] tabular-nums">
                  {summary.blocked_responses} of {summary.total_evaluations} checked responses blocked
                </p>
              </div>
              <div className="rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] p-4">
                <p className="text-xs font-medium text-[#64748B]">Supervisor Escalations</p>
                <p className="mt-1 text-2xl font-semibold text-[#9A3412] tabular-nums">
                  {summary.escalations}
                </p>
                <p className="mt-0.5 text-[11px] text-[#64748B] tabular-nums">
                  {summary.human_reviews} held for human review
                </p>
              </div>
              <div className="rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] p-4">
                <p className="text-xs font-medium text-[#64748B]">Processing Time (Avg / p95)</p>
                <p className="mt-1 text-2xl font-semibold text-[#0F172A] tabular-nums">
                  {summary.avg_evaluation_ms.toFixed(1)} ms
                </p>
                <p className="mt-0.5 text-[11px] text-[#64748B] tabular-nums">
                  p95: {summary.p95_evaluation_ms.toFixed(1)} ms
                </p>
              </div>
            </div>

            <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
              <div className="rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] p-5">
                <h3 className="text-sm font-semibold text-[#0F172A]">Decisions Over Time</h3>
                <div className="mt-4 h-60">
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={trendData} margin={{ top: 8, right: 12, left: -16, bottom: 8 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#EFECE7" vertical={false} />
                      <XAxis dataKey="label" tick={{ fontSize: 10, fill: '#64748B' }} tickLine={false} axisLine={false} />
                      <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#64748B' }} tickLine={false} axisLine={false} />
                      <Tooltip contentStyle={{ backgroundColor: '#FFFFFF', borderColor: '#E4E2DD', borderRadius: '6px', fontSize: '12px' }} />
                      <Legend wrapperStyle={{ fontSize: '11px' }} />
                      <Line type="monotone" dataKey="allowed" name="Allowed" stroke="#16A34A" strokeWidth={2} />
                      <Line type="monotone" dataKey="intervened" name="Blocked / Escalated" stroke="#DC2626" strokeWidth={2} />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              </div>

              <div className="rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] p-5">
                <h3 className="text-sm font-semibold text-[#0F172A]">Decision Share</h3>
                <div className="mt-4 h-60">
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart>
                      <Pie data={interventionData} dataKey="value" nameKey="name" cx="50%" cy="50%" innerRadius={52} outerRadius={84} paddingAngle={2}>
                        {interventionData.map((entry) => (
                          <Cell key={entry.name} fill={entry.color} />
                        ))}
                      </Pie>
                      <Tooltip contentStyle={{ backgroundColor: '#FFFFFF', borderColor: '#E4E2DD', borderRadius: '6px', fontSize: '12px' }} />
                      <Legend wrapperStyle={{ fontSize: '11px' }} />
                    </PieChart>
                  </ResponsiveContainer>
                </div>
              </div>

              <div className="rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] p-5">
                <h3 className="text-sm font-semibold text-[#0F172A]">Violation Categories</h3>
                <div className="mt-4 h-60">
                  {categoryData.length > 0 ? (
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={categoryData} layout="vertical" margin={{ top: 4, right: 16, left: 10, bottom: 4 }}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#EFECE7" horizontal={false} />
                        <XAxis type="number" allowDecimals={false} tick={{ fontSize: 11, fill: '#64748B' }} tickLine={false} axisLine={false} />
                        <YAxis type="category" dataKey="name" width={155} tick={{ fontSize: 11, fill: '#0F172A' }} tickLine={false} axisLine={false} />
                        <Tooltip contentStyle={{ backgroundColor: '#FFFFFF', borderColor: '#E4E2DD', borderRadius: '6px', fontSize: '12px' }} />
                        <Bar dataKey="count" name="Findings" fill="#1E3A8A" radius={[0, 4, 4, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  ) : (
                    <div className="flex h-full items-center justify-center text-xs text-[#64748B]">
                      No policy violations recorded yet.
                    </div>
                  )}
                </div>
              </div>

              <div className="rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] p-5">
                <h3 className="text-sm font-semibold text-[#0F172A]">Language Distribution</h3>
                <div className="mt-4 h-60">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={languageData} margin={{ top: 8, right: 16, left: -16, bottom: 8 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#EFECE7" vertical={false} />
                      <XAxis dataKey="language" tick={{ fontSize: 11, fill: '#0F172A' }} tickLine={false} axisLine={false} />
                      <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#64748B' }} tickLine={false} axisLine={false} />
                      <Tooltip contentStyle={{ backgroundColor: '#FFFFFF', borderColor: '#E4E2DD', borderRadius: '6px', fontSize: '12px' }} />
                      <Bar dataKey="count" name="Calls" radius={[4, 4, 0, 0]}>
                        {languageData.map((entry) => (
                          <Cell key={entry.language} fill={entry.fill} />
                        ))}
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>
            </div>
          </div>
        )
      ) : (
        /* Audit History Tab */
        <div className="space-y-4">
          <div className="grid grid-cols-1 gap-3 rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] p-4 sm:grid-cols-3">
            <div className="relative">
              <Search className="absolute left-3 top-2.5 h-3.5 w-3.5 text-[#64748B]" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search message text or ID..."
                className="w-full rounded-md border border-[#E4E2DD] bg-[#F9F8F6] pl-8 pr-3 py-1.5 text-xs text-[#0F172A] focus:border-[#1E3A8A] focus:bg-[#FFFFFF] focus:outline-none"
              />
            </div>
            <input
              type="text"
              value={callIdFilter}
              onChange={(e) => {
                setOffset(0);
                setCallIdFilter(e.target.value);
              }}
              placeholder="Filter by Conversation ID..."
              className="rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-3 py-1.5 text-xs text-[#0F172A] focus:border-[#1E3A8A] focus:bg-[#FFFFFF] focus:outline-none"
            />
            <select
              value={actionFilter}
              onChange={(e) => {
                setOffset(0);
                setActionFilter(e.target.value as DecisionAction | '');
              }}
              className="rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-3 py-1.5 text-xs text-[#0F172A]"
            >
              <option value="">All Decisions</option>
              {(['ALLOW', 'WARN', 'BLOCK', 'ESCALATE', 'HUMAN_REVIEW'] as DecisionAction[]).map((a) => (
                <option key={a} value={a}>
                  {formatDecisionLabel(a)}
                </option>
              ))}
            </select>
          </div>

          {loadingAudit ? (
            <LoadingState label="Loading permanent audit history..." />
          ) : displayedLogs.length === 0 ? (
            <EmptyState title="No audit records found" description="No records matched the current filters." />
          ) : (
            <div className="rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-[#F9F8F6] text-[11px] font-medium uppercase tracking-wider text-[#64748B]">
                    <tr>
                      <th className="w-8 px-3 py-2.5" />
                      <th className="px-4 py-2.5">Conversation</th>
                      <th className="px-4 py-2.5">Decision</th>
                      <th className="px-4 py-2.5">Reason</th>
                      <th className="px-4 py-2.5">Policy Triggered</th>
                      <th className="px-4 py-2.5">
                        <button
                          type="button"
                          onClick={() => setSortAsc((v) => !v)}
                          className="inline-flex items-center gap-1 hover:text-[#0F172A]"
                        >
                          Time <ArrowUpDown className="h-3 w-3" />
                        </button>
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#EFECE7]">
                    {displayedLogs.map((row) => {
                      const isOpen = !!expanded[row.audit_id];
                      const techOpen = !!techExpanded[row.audit_id];
                      const isCustomer = row.model_prediction === null && row.triggered_rules.length === 0;
                      const primaryCat = row.triggered_rules[0]?.category || row.model_prediction || 'safe';
                      const policyIds = Array.from(new Set(row.triggered_rules.map((r) => r.policy_id)));

                      return (
                        <React.Fragment key={row.audit_id}>
                          <tr
                            onClick={() => setExpanded((p) => ({ ...p, [row.audit_id]: !p[row.audit_id] }))}
                            className="cursor-pointer hover:bg-[#F9F8F6]/80"
                          >
                            <td className="px-3 py-3 text-[#64748B]">
                              {isOpen ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
                            </td>
                            <td className="px-4 py-3 font-mono text-[11px] font-medium text-[#0F172A] whitespace-nowrap">
                              {row.call_id}
                            </td>
                            <td className="px-4 py-3">
                              <DecisionBadge action={row.intervention_action} compact />
                            </td>
                            <td className="px-4 py-3 max-w-md truncate text-[#475569]">
                              {isCustomer
                                ? 'Customer statement added to conversation context.'
                                : explainInterventionPlain(row.intervention_action, primaryCat)}
                            </td>
                            <td className="px-4 py-3 text-[#0F172A] whitespace-nowrap">
                              {isCustomer
                                ? 'None (Customer)'
                                : policyIds.length > 0
                                ? formatCategoryLabel(row.triggered_rules[0]?.category)
                                : 'No violation'}
                            </td>
                            <td className="px-4 py-3 text-[#64748B] whitespace-nowrap tabular-nums">
                              {new Date(row.timestamp).toLocaleString()}
                            </td>
                          </tr>

                          {/* Level 2: Expanded Decision Details */}
                          {isOpen && (
                            <tr className="bg-[#F9F8F6]/70">
                              <td colSpan={6} className="px-6 py-4">
                                <div className="rounded-md border border-[#E4E2DD] bg-white p-4 space-y-3 text-xs">
                                  <div>
                                    <p className="text-[11px] font-medium uppercase tracking-wider text-[#64748B]">
                                      Recorded Message (PII-Redacted)
                                    </p>
                                    <p className="mt-1 rounded-md border border-[#EFECE7] bg-[#F9F8F6] p-2.5 text-[#0F172A]">
                                      {row.candidate_response}
                                    </p>
                                  </div>

                                  {row.triggered_rules.length > 0 && (
                                    <div>
                                      <p className="text-[11px] font-medium uppercase tracking-wider text-[#64748B]">
                                        Triggered Rules
                                      </p>
                                      <ul className="mt-1 space-y-1 text-[11px] text-[#475569]">
                                        {row.triggered_rules.map((rf) => (
                                          <li key={rf.rule_id}>
                                            <span className="font-medium text-[#0F172A]">
                                              {formatCategoryLabel(rf.category)}:
                                            </span>{' '}
                                            {rf.reason}
                                            {rf.matched_evidence && (
                                              <span className="ml-1.5 font-mono text-[#64748B]">
                                                [{rf.matched_evidence}]
                                              </span>
                                            )}
                                          </li>
                                        ))}
                                      </ul>
                                    </div>
                                  )}

                                  {/* Level 3: Technical Details */}
                                  <div className="border-t border-[#EFECE7] pt-2.5">
                                    <button
                                      type="button"
                                      onClick={() =>
                                        setTechExpanded((p) => ({ ...p, [row.audit_id]: !p[row.audit_id] }))
                                      }
                                      className="inline-flex items-center gap-1 text-[11px] font-medium text-[#64748B] hover:text-[#0F172A]"
                                    >
                                      {techOpen ? (
                                        <ChevronDown className="h-3 w-3" />
                                      ) : (
                                        <ChevronRight className="h-3 w-3" />
                                      )}
                                      {techOpen ? 'Hide technical details' : 'Technical details'}
                                    </button>
                                    {techOpen && (
                                      <div className="mt-2.5 grid grid-cols-1 gap-2 sm:grid-cols-3 rounded-md bg-[#F9F8F6] p-3 text-[11px] text-[#475569]">
                                        <div>
                                          Classification:{' '}
                                          <span className="font-mono text-[#0F172A]">
                                            {row.model_prediction || 'N/A'}
                                          </span>
                                        </div>
                                        <div>
                                          Confidence:{' '}
                                          <span className="font-mono text-[#0F172A] tabular-nums">
                                            {row.model_confidence !== null
                                              ? `${(row.model_confidence * 100).toFixed(1)}%`
                                              : '—'}
                                          </span>
                                        </div>
                                        <div>
                                          Processing time:{' '}
                                          <span className="font-mono text-[#0F172A] tabular-nums">
                                            {row.evaluation_duration_ms.toFixed(1)} ms
                                          </span>
                                        </div>
                                        <div>
                                          Policy IDs:{' '}
                                          <span className="font-mono text-[#0F172A]">
                                            {policyIds.length ? policyIds.join(', ') : 'None'}
                                          </span>
                                        </div>
                                        <div>
                                          Event ID: <span className="font-mono text-[#0F172A]">{row.event_id}</span>
                                        </div>
                                        <div>
                                          Active model &amp; bundle:{' '}
                                          <span className="font-mono text-[#0F172A]">
                                            {row.model_version} · {row.policy_version}
                                          </span>
                                        </div>
                                      </div>
                                    )}
                                  </div>
                                </div>
                              </td>
                            </tr>
                          )}
                        </React.Fragment>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              <div className="flex items-center justify-between border-t border-[#E4E2DD] bg-[#F9F8F6]/60 px-5 py-3 text-xs text-[#64748B] tabular-nums">
                <span>
                  Showing {offset + 1} – {offset + logs.length}
                </span>
                <div className="flex gap-2">
                  <button
                    type="button"
                    disabled={offset === 0}
                    onClick={() => setOffset((o) => Math.max(0, o - PAGE_SIZE))}
                    className="rounded-md border border-[#E4E2DD] bg-white px-3 py-1 font-medium text-[#0F172A] disabled:opacity-40"
                  >
                    Previous
                  </button>
                  <button
                    type="button"
                    disabled={logs.length < PAGE_SIZE}
                    onClick={() => setOffset((o) => o + PAGE_SIZE)}
                    className="rounded-md border border-[#E4E2DD] bg-white px-3 py-1 font-medium text-[#0F172A] disabled:opacity-40"
                  >
                    Next
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
