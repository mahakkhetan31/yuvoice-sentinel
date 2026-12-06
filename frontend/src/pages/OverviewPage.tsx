import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Activity,
  ArrowUpRight,
  CheckCircle2,
  Eye,
  PhoneCall,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  UserCog,
} from 'lucide-react';
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { ApiError, sentinelApi } from '../api/client';
import { EmptyState, ErrorBanner, LoadingState } from '../components/StateViews';
import { DecisionBadge, formatCategoryLabel } from '../components/StatusBadge';
import type { AnalyticsSummaryOut, AuditLogOut, DecisionAction, ReadinessResponse } from '../types/sentinel';

const ACTION_COLORS: Record<DecisionAction, string> = {
  ALLOW: '#16A34A',
  WARN: '#D97706',
  BLOCK: '#DC2626',
  ESCALATE: '#EA580C',
  HUMAN_REVIEW: '#4F46E5',
};

const ACTION_LABELS: Record<DecisionAction, string> = {
  ALLOW: 'Allowed',
  WARN: 'Warned',
  BLOCK: 'Blocked',
  ESCALATE: 'Escalated',
  HUMAN_REVIEW: 'Human Review',
};

function formatShortTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

export const OverviewPage: React.FC = () => {
  const navigate = useNavigate();
  const [analytics, setAnalytics] = useState<AnalyticsSummaryOut | null>(null);
  const [recentAudits, setRecentAudits] = useState<AuditLogOut[]>([]);
  const [readiness, setReadiness] = useState<ReadinessResponse | null>(null);
  const [activityFilter, setActivityFilter] = useState<'ALL' | 'ALLOW' | 'BLOCK' | 'ATTENTION'>('ALL');
  const [lastUpdated, setLastUpdated] = useState<string>('');
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<{ message: string; status?: number } | null>(null);

  const loadData = useCallback(async (isManual = false) => {
    if (isManual) setRefreshing(true);
    else setLoading(true);
    setError(null);

    try {
      const [readyRes, summaryRes, auditRes] = await Promise.all([
        sentinelApi.getReady(),
        sentinelApi.getAnalyticsSummary(),
        sentinelApi.listAuditLogs({ limit: 25 }),
      ]);
      setReadiness(readyRes.data);
      setAnalytics(summaryRes);
      setRecentAudits(auditRes);
      setLastUpdated(new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }));
    } catch (err) {
      if (err instanceof ApiError) setError({ message: err.message, status: err.status });
      else setError({ message: 'Unable to load operational overview.' });
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    loadData(false);
  }, [loadData]);

  const decisionChartData = useMemo(() => {
    if (!analytics) return [];
    const actions: DecisionAction[] = ['ALLOW', 'WARN', 'BLOCK', 'ESCALATE', 'HUMAN_REVIEW'];
    return actions.map((action) => ({
      name: ACTION_LABELS[action],
      count: analytics.decision_breakdown[action] ?? 0,
      fill: ACTION_COLORS[action],
    }));
  }, [analytics]);

  const filteredActivity = useMemo(() => {
    return recentAudits
      .filter((row) => {
        if (activityFilter === 'ALLOW') return row.intervention_action === 'ALLOW';
        if (activityFilter === 'BLOCK') return row.intervention_action === 'BLOCK';
        if (activityFilter === 'ATTENTION') {
          return row.intervention_action === 'ESCALATE' || row.intervention_action === 'HUMAN_REVIEW';
        }
        return true;
      })
      .slice(0, 8);
  }, [recentAudits, activityFilter]);

  if (loading) return <LoadingState label="Loading compliance operations overview..." />;

  const isEmptyDb =
    analytics !== null && analytics.total_calls === 0 && analytics.total_evaluations === 0 && recentAudits.length === 0;

  const summaryCards = [
    {
      label: 'Calls monitored',
      value: analytics?.total_calls ?? 0,
      sub: `${analytics?.active_calls ?? 0} active`,
      icon: PhoneCall,
      accent: 'text-[#1E3A8A] bg-[#EFF4FF]',
      onClick: () => navigate('/conversations'),
    },
    {
      label: 'Responses checked',
      value: analytics?.total_evaluations ?? 0,
      sub: analytics && analytics.total_evaluations > 0 ? `${analytics.total_violations} flagged` : 'No checks yet',
      icon: Activity,
      accent: 'text-[#334155] bg-[#F1F5F9]',
      onClick: () => navigate('/insights?tab=audit'),
    },
    {
      label: 'Responses allowed',
      value: analytics?.allowed_responses ?? 0,
      sub: 'Delivered to customer',
      icon: CheckCircle2,
      accent: 'text-[#166534] bg-[#F0FDF4]',
      onClick: () => navigate('/insights?tab=audit&action=ALLOW'),
    },
    {
      label: 'Responses blocked',
      value: analytics?.blocked_responses ?? 0,
      sub: 'Withheld before delivery',
      icon: ShieldAlert,
      accent: 'text-[#991B1B] bg-[#FEF2F2]',
      onClick: () => navigate('/insights?tab=audit&action=BLOCK'),
    },
    {
      label: 'Escalations',
      value: analytics?.escalations ?? 0,
      sub: 'Supervisor transfer',
      icon: UserCog,
      accent: 'text-[#9A3412] bg-[#FFF7ED]',
      onClick: () => navigate('/insights?tab=audit&action=ESCALATE'),
    },
    {
      label: 'Pending human reviews',
      value: analytics?.human_reviews ?? 0,
      sub: 'Awaiting verification',
      icon: Eye,
      accent: 'text-[#3730A3] bg-[#EEF2FF]',
      onClick: () => navigate('/insights?tab=audit&action=HUMAN_REVIEW'),
    },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-[13px] text-[#475569]">
          Monitor collection conversations and prevent policy violations before customer delivery.
        </p>
        <div className="flex items-center gap-3">
          {lastUpdated && <span className="text-xs text-[#64748B]">Updated {lastUpdated}</span>}
          <button
            type="button"
            onClick={() => loadData(true)}
            disabled={refreshing}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#E4E2DD] bg-[#FFFFFF] px-3 py-1.5 text-xs font-medium text-[#0F172A] hover:bg-[#F9F8F6] disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        </div>
      </div>

      {error && <ErrorBanner message={error.message} statusCode={error.status} onRetry={() => loadData(true)} />}

      {/* 6 Compact Operational KPIs */}
      <div className="grid grid-cols-2 gap-3.5 sm:grid-cols-3 xl:grid-cols-6">
        {summaryCards.map((card) => {
          const Icon = card.icon;
          return (
            <button
              key={card.label}
              type="button"
              onClick={card.onClick}
              className="group text-left rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] p-4 transition-colors hover:border-[#CBD5E1]"
            >
              <div className="flex items-center justify-between">
                <span className={`inline-flex h-7 w-7 items-center justify-center rounded-md ${card.accent}`}>
                  <Icon className="h-3.5 w-3.5" />
                </span>
                <ArrowUpRight className="h-3.5 w-3.5 text-[#94A3B8] opacity-0 transition-opacity group-hover:opacity-100" />
              </div>
              <p className="mt-3 text-2xl font-semibold tracking-tight text-[#0F172A] tabular-nums">
                {analytics ? card.value.toLocaleString() : '—'}
              </p>
              <p className="mt-0.5 text-xs font-medium text-[#0F172A]">{card.label}</p>
              <p className="mt-0.5 text-[11px] text-[#64748B]">{card.sub}</p>
            </button>
          );
        })}
      </div>

      {/* Service Status Bar */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] px-5 py-3.5">
        <div className="flex items-center gap-3">
          <span
            className={`inline-flex h-8 w-8 items-center justify-center rounded-md border ${
              readiness?.status === 'ready'
                ? 'border-[#BBF7D0] bg-[#F0FDF4] text-[#166534]'
                : 'border-[#FECACA] bg-[#FEF2F2] text-[#991B1B]'
            }`}
          >
            <ShieldCheck className="h-4 w-4" />
          </span>
          <div>
            <p className="text-xs font-semibold text-[#0F172A]">
              Service status: {readiness?.status === 'ready' ? 'Operational' : 'Attention needed'}
            </p>
            <p className="text-[11px] text-[#64748B]">
              {readiness
                ? `${readiness.active_policies_count} recovery policies active and screening outgoing responses.`
                : 'Checking compliance service readiness...'}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => navigate('/compliance')}
            className="rounded-md border border-[#E4E2DD] bg-[#FFFFFF] px-3 py-1.5 text-xs font-medium text-[#0F172A] hover:bg-[#F9F8F6]"
          >
            View Policies
          </button>
          <button
            type="button"
            onClick={() => navigate('/conversations')}
            className="rounded-md bg-[#1E3A8A] px-3.5 py-1.5 text-xs font-medium text-white hover:bg-[#172554]"
          >
            Open Conversations
          </button>
        </div>
      </div>

      {isEmptyDb ? (
        <EmptyState
          title="No conversations recorded yet"
          description="Operational totals, decisions, and recent call checks will appear here once collection conversations are processed."
          action={
            <button
              type="button"
              onClick={() => navigate('/conversations')}
              className="rounded-md bg-[#1E3A8A] px-4 py-2 text-xs font-medium text-white hover:bg-[#172554]"
            >
              Start in Conversations
            </button>
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12 items-start">
          {/* Decisions Chart */}
          <div className="lg:col-span-5 rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] p-5">
            <h2 className="text-sm font-semibold text-[#0F172A]">Decisions</h2>
            <p className="mt-0.5 text-xs text-[#64748B]">Distribution of outcomes across checked responses</p>
            <div className="mt-4 h-60">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={decisionChartData} margin={{ top: 8, right: 8, left: -18, bottom: 8 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#EFECE7" vertical={false} />
                  <XAxis dataKey="name" tick={{ fontSize: 10, fill: '#64748B' }} tickLine={false} axisLine={false} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#64748B' }} tickLine={false} axisLine={false} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#FFFFFF',
                      borderColor: '#E4E2DD',
                      borderRadius: '6px',
                      fontSize: '12px',
                    }}
                  />
                  <Bar dataKey="count" name="Responses" radius={[4, 4, 0, 0]}>
                    {decisionChartData.map((entry) => (
                      <Cell key={entry.name} fill={entry.fill} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>

          {/* Recent Activity Table with Filter */}
          <div className="lg:col-span-7 rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E4E2DD] px-5 py-3.5">
              <div>
                <h2 className="text-sm font-semibold text-[#0F172A]">Recent Activity</h2>
                <p className="text-xs text-[#64748B]">Latest conversation checks</p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <div className="inline-flex rounded-md border border-[#E4E2DD] bg-[#F9F8F6] p-0.5 text-[11px]">
                  {[
                    { key: 'ALL', label: 'All' },
                    { key: 'ALLOW', label: 'Allowed' },
                    { key: 'BLOCK', label: 'Blocked' },
                    { key: 'ATTENTION', label: 'Needs attention' },
                  ].map((item) => (
                    <button
                      key={item.key}
                      type="button"
                      onClick={() => setActivityFilter(item.key as 'ALL' | 'ALLOW' | 'BLOCK' | 'ATTENTION')}
                      className={`rounded px-2 py-1 font-medium transition-colors ${
                        activityFilter === item.key ? 'bg-[#FFFFFF] text-[#0F172A] shadow-2xs' : 'text-[#64748B] hover:text-[#0F172A]'
                      }`}
                    >
                      {item.label}
                    </button>
                  ))}
                </div>
                <button
                  type="button"
                  onClick={() => navigate('/insights?tab=audit')}
                  className="text-xs font-medium text-[#1E3A8A] hover:underline"
                >
                  View all
                </button>
              </div>
            </div>

            {filteredActivity.length === 0 ? (
              <div className="px-5 py-10 text-center text-xs text-[#64748B]">
                No recent records match this filter.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-[#F9F8F6] text-[11px] font-medium uppercase tracking-wider text-[#64748B]">
                    <tr>
                      <th className="px-5 py-2.5">Time</th>
                      <th className="px-5 py-2.5">Conversation</th>
                      <th className="px-5 py-2.5">Reason / Finding</th>
                      <th className="px-5 py-2.5">Decision</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#EFECE7]">
                    {filteredActivity.map((row) => {
                      const isCustomerContext = row.model_prediction === null && row.triggered_rules.length === 0;
                      const primaryCategory = row.triggered_rules[0]?.category || row.model_prediction || 'safe';
                      return (
                        <tr key={row.audit_id} className="hover:bg-[#F9F8F6]/70">
                          <td className="px-5 py-3 text-[#64748B] whitespace-nowrap tabular-nums">
                            {formatShortTime(row.timestamp)}
                          </td>
                          <td className="px-5 py-3">
                            <button
                              type="button"
                              onClick={() => navigate(`/conversations?call=${encodeURIComponent(row.call_id)}`)}
                              className="font-mono text-[11px] font-medium text-[#1E3A8A] hover:underline"
                            >
                              {row.call_id}
                            </button>
                          </td>
                          <td className="px-5 py-3 text-[#0F172A]">
                            {isCustomerContext ? 'Customer statement' : formatCategoryLabel(primaryCategory)}
                          </td>
                          <td className="px-5 py-3">
                            <DecisionBadge action={row.intervention_action} compact />
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
