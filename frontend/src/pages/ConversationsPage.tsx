import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  ChevronDown,
  ChevronUp,
  Headphones,
  MessageSquare,
  Plus,
  RefreshCw,
  Search,
  Send,
  ShieldAlert,
  User,
} from 'lucide-react';
import { ApiError, sentinelApi } from '../api/client';
import { EmptyState, ErrorBanner, LoadingState } from '../components/StateViews';
import {
  DecisionBadge,
  explainInterventionPlain,
  formatCategoryLabel,
  formatDecisionLabel,
} from '../components/StatusBadge';
import { useToast } from '../components/ToastContext';
import type { AuditLogOut, AuthState, CallDetailOut, CallSummaryOut, Speaker } from '../types/sentinel';

function formatLocalIsoTimestamp(): string {
  const now = new Date();
  const offsetMin = -now.getTimezoneOffset();
  const sign = offsetMin >= 0 ? '+' : '-';
  const absMin = Math.abs(offsetMin);
  const hh = String(Math.floor(absMin / 60)).padStart(2, '0');
  const mm = String(absMin % 60).padStart(2, '0');
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}T${pad(now.getHours())}:${pad(
    now.getMinutes()
  )}:${pad(now.getSeconds())}${sign}${hh}:${mm}`;
}

function generateUniqueCallPair(): { callId: string; customerId: string } {
  const token = `${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`;
  return {
    callId: `call_${token}`,
    customerId: `cust_${token}`,
  };
}

export const ConversationsPage: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();
  const { pushToast } = useToast();

  // Remembers paired customer references for test calls created during this session
  const sessionCustomerMapRef = useRef<Record<string, string>>({});

  const [calls, setCalls] = useState<CallSummaryOut[]>([]);
  const [selectedCallId, setSelectedCallId] = useState<string>(searchParams.get('call') || '');
  const [callDetail, setCallDetail] = useState<CallDetailOut | null>(null);
  const [callAudits, setCallAudits] = useState<Record<string, AuditLogOut>>({});
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState<string>('ALL');
  const [loadingCalls, setLoadingCalls] = useState(true);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [error, setError] = useState<{ message: string; status?: number } | null>(null);

  // Strict 3-level progressive disclosure per message
  const [expandedDecision, setExpandedDecision] = useState<Record<string, boolean>>({});
  const [expandedTechnical, setExpandedTechnical] = useState<Record<string, boolean>>({});

  // Composer state
  const [composerOpen, setComposerOpen] = useState(false);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [draftCallId, setDraftCallId] = useState(() => generateUniqueCallPair().callId);
  const [draftCustomerId, setDraftCustomerId] = useState(() => `cust_${Date.now().toString(36)}`);
  const [draftSpeaker, setDraftSpeaker] = useState<Speaker>('agent');
  const [draftAuth, setDraftAuth] = useState<AuthState>('VERIFIED');
  const [draftHour, setDraftHour] = useState<number>(() => new Date().getHours());
  const [draftText, setDraftText] = useState('');
  const [submittingTurn, setSubmittingTurn] = useState(false);

  const loadCalls = useCallback(async () => {
    setLoadingCalls(true);
    setError(null);
    try {
      const list = await sentinelApi.listCalls({ limit: 100 });
      setCalls(list);
      if (!selectedCallId && list.length > 0) {
        setSelectedCallId(list[0].call_id);
      }
    } catch (err) {
      if (err instanceof ApiError) setError({ message: err.message, status: err.status });
      else setError({ message: 'Unable to load collection conversations.' });
    } finally {
      setLoadingCalls(false);
    }
  }, [selectedCallId]);

  const loadCallDetail = useCallback(
    async (callId: string) => {
      if (!callId) {
        setCallDetail(null);
        return;
      }
      setLoadingDetail(true);
      try {
        const [detail, audits] = await Promise.all([
          sentinelApi.getCallDetail(callId),
          sentinelApi.listAuditLogs({ call_id: callId, limit: 200 }),
        ]);
        setCallDetail(detail);
        const map: Record<string, AuditLogOut> = {};
        for (const a of audits) {
          map[a.event_id] = a;
        }
        setCallAudits(map);
      } catch (err) {
        if (err instanceof ApiError) {
          pushToast('Unable to load conversation', err.message, 'error');
        }
      } finally {
        setLoadingDetail(false);
      }
    },
    [pushToast]
  );

  useEffect(() => {
    loadCalls();
  }, [loadCalls]);

  useEffect(() => {
    if (selectedCallId) loadCallDetail(selectedCallId);
  }, [selectedCallId, loadCallDetail]);

  const selectCall = (callId: string) => {
    setSelectedCallId(callId);
    setSearchParams({ call: callId });
  };

  const handleOpenComposerForNew = () => {
    const fresh = generateUniqueCallPair();
    sessionCustomerMapRef.current[fresh.callId] = fresh.customerId;
    setDraftCallId(fresh.callId);
    setDraftCustomerId(fresh.customerId);
    setDraftHour(new Date().getHours());
    setComposerOpen(true);
  };

  const handleContinueSelectedCall = () => {
    if (!selectedCallId) {
      handleOpenComposerForNew();
      return;
    }
    const knownCustomer = sessionCustomerMapRef.current[selectedCallId];
    setDraftCallId(selectedCallId);
    if (knownCustomer) {
      setDraftCustomerId(knownCustomer);
    }
    setDraftHour(new Date().getHours());
    setComposerOpen(true);
  };

  const filteredCalls = useMemo(() => {
    return calls.filter((c) => {
      if (statusFilter !== 'ALL' && c.status !== statusFilter) return false;
      if (search.trim()) {
        const q = search.trim().toLowerCase();
        return c.call_id.toLowerCase().includes(q) || c.agent_id.toLowerCase().includes(q);
      }
      return true;
    });
  }, [calls, search, statusFilter]);

  const handleSubmitTurn = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!draftText.trim()) return;
    setSubmittingTurn(true);
    try {
      const targetCall = draftCallId.trim();
      const targetCust = draftCustomerId.trim();
      sessionCustomerMapRef.current[targetCall] = targetCust;

      const matchingCall = calls.find((c) => c.call_id === targetCall);
      const nextSeq = matchingCall ? matchingCall.last_sequence_no + 1 : 1;
      const payload = {
        call_id: targetCall,
        event_id: `evt_${Date.now()}`,
        agent_id: 'agent_ops_01',
        customer_id: targetCust,
        speaker: draftSpeaker,
        text: draftText.trim(),
        timestamp: formatLocalIsoTimestamp(),
        language: 'en',
        sequence_no: nextSeq,
        auth_state: draftAuth,
        metadata: { calling_hour_local: draftHour },
      };
      const res =
        draftSpeaker === 'agent'
          ? await sentinelApi.evaluateGateway(payload)
          : await sentinelApi.ingestEvent(payload);

      pushToast(
        draftSpeaker === 'customer'
          ? 'Customer statement recorded'
          : `Decision: ${formatDecisionLabel(res.intervention_action)}`,
        explainInterventionPlain(
          res.intervention_action,
          res.triggered_rules[0]?.category || res.nlp_prediction?.predicted_label
        ),
        res.allowed ? 'success' : 'info'
      );
      setDraftText('');
      setComposerOpen(false);
      await loadCalls();
      selectCall(res.call_id);
      await loadCallDetail(res.call_id);
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Unable to process message.';
      pushToast('Message rejected', msg, 'error');
    } finally {
      setSubmittingTurn(false);
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-[13px] text-[#475569]">
          Review collection call timelines, compliance decisions, and customer context.
        </p>
        <div className="flex flex-wrap items-center gap-2">
          {selectedCallId && (
            <button
              type="button"
              onClick={handleContinueSelectedCall}
              className="inline-flex items-center gap-1.5 rounded-md border border-[#E4E2DD] bg-[#FFFFFF] px-3 py-1.5 text-xs font-medium text-[#0F172A] hover:bg-[#F9F8F6]"
            >
              <Send className="h-3.5 w-3.5 text-[#1E3A8A]" />
              Reply in Selected Call
            </button>
          )}
          <button
            type="button"
            onClick={handleOpenComposerForNew}
            className="inline-flex items-center gap-1.5 rounded-md bg-[#1E3A8A] px-3.5 py-1.5 text-xs font-medium text-white hover:bg-[#172554]"
          >
            <Plus className="h-3.5 w-3.5" />
            Send Test Message
          </button>
          <button
            type="button"
            onClick={() => {
              loadCalls();
              if (selectedCallId) loadCallDetail(selectedCallId);
            }}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#E4E2DD] bg-[#FFFFFF] px-3 py-1.5 text-xs font-medium text-[#0F172A] hover:bg-[#F9F8F6]"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
        </div>
      </div>

      {error && <ErrorBanner message={error.message} statusCode={error.status} onRetry={loadCalls} />}

      {composerOpen && (
        <form onSubmit={handleSubmitTurn} className="rounded-lg border border-[#C7D7FE] bg-[#FFFFFF] p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#EFECE7] pb-3">
            <div>
              <h2 className="text-sm font-semibold text-[#0F172A]">Send Test Message</h2>
              <p className="text-xs text-[#64748B]">
                Customer turns update conversation context. Collection agent replies are screened against recovery policies.
              </p>
            </div>
            <button
              type="button"
              onClick={() => setComposerOpen(false)}
              className="text-xs font-medium text-[#64748B] hover:text-[#0F172A]"
            >
              Cancel
            </button>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div>
              <label className="block text-[11px] font-medium text-[#475569]">Speaker</label>
              <select
                value={draftSpeaker}
                onChange={(e) => setDraftSpeaker(e.target.value as Speaker)}
                className="mt-1 w-full rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-3 py-2 text-xs text-[#0F172A]"
              >
                <option value="customer">Customer (updates context)</option>
                <option value="agent">Collection Agent (checked by policy)</option>
              </select>
            </div>

            <div>
              <label className="block text-[11px] font-medium text-[#475569]">Customer Verification</label>
              <select
                value={draftAuth}
                onChange={(e) => setDraftAuth(e.target.value as AuthState)}
                className="mt-1 w-full rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-3 py-2 text-xs text-[#0F172A]"
              >
                <option value="VERIFIED">Verified</option>
                <option value="KYC_PENDING">KYC Pending</option>
                <option value="UNVERIFIED">Unverified</option>
              </select>
            </div>

            <div>
              <label className="block text-[11px] font-medium text-[#475569]">Active Conversation</label>
              <div className="mt-1 flex items-center gap-2">
                <span className="flex-1 truncate rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-3 py-2 font-mono text-[11px] text-[#0F172A]">
                  {draftCallId}
                </span>
                <button
                  type="button"
                  onClick={handleOpenComposerForNew}
                  className="shrink-0 rounded-md border border-[#E4E2DD] bg-[#FFFFFF] px-2.5 py-2 text-[11px] font-medium text-[#1E3A8A] hover:bg-[#F9F8F6]"
                >
                  New Call
                </button>
              </div>
            </div>
          </div>

          <div>
            <label className="block text-[11px] font-medium text-[#475569]">Message</label>
            <textarea
              rows={2}
              value={draftText}
              onChange={(e) => setDraftText(e.target.value)}
              placeholder="Enter customer statement or agent response (e.g., Please pay your EMI via the approved payment channel.)"
              required
              className="mt-1 w-full rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-3 py-2 text-xs text-[#0F172A] focus:border-[#1E3A8A] focus:bg-[#FFFFFF] focus:outline-none"
            />
          </div>

          <div>
            <button
              type="button"
              onClick={() => setAdvancedOpen((v) => !v)}
              className="inline-flex items-center gap-1 text-[11px] font-medium text-[#64748B] hover:text-[#0F172A]"
            >
              {advancedOpen ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
              Conversation identifiers &amp; calling hour
            </button>
            {advancedOpen && (
              <div className="mt-2.5 grid grid-cols-1 gap-3 rounded-md border border-[#EFECE7] bg-[#F9F8F6] p-3 sm:grid-cols-3 text-xs">
                <div>
                  <label className="block text-[11px] font-medium text-[#475569]">Conversation ID</label>
                  <input
                    type="text"
                    value={draftCallId}
                    onChange={(e) => setDraftCallId(e.target.value)}
                    required
                    className="mt-1 w-full rounded-md border border-[#E4E2DD] bg-[#FFFFFF] px-2.5 py-1.5 font-mono text-[11px]"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-[#475569]">Customer Reference</label>
                  <input
                    type="text"
                    value={draftCustomerId}
                    onChange={(e) => setDraftCustomerId(e.target.value)}
                    required
                    className="mt-1 w-full rounded-md border border-[#E4E2DD] bg-[#FFFFFF] px-2.5 py-1.5 font-mono text-[11px]"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-[#475569]">Local Calling Hour (0–23)</label>
                  <input
                    type="number"
                    min={0}
                    max={23}
                    value={draftHour}
                    onChange={(e) => setDraftHour(Number(e.target.value))}
                    className="mt-1 w-full rounded-md border border-[#E4E2DD] bg-[#FFFFFF] px-2.5 py-1.5 text-xs tabular-nums"
                  />
                </div>
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 pt-1 text-[11px] text-[#64748B]">
            <span>Permitted calling window: 08:00–19:00 local time · Customer identity stays bound per conversation.</span>
            <button
              type="submit"
              disabled={submittingTurn}
              className="inline-flex items-center gap-1.5 rounded-md bg-[#1E3A8A] px-4 py-2 text-xs font-medium text-white hover:bg-[#172554] disabled:opacity-50"
            >
              <Send className="h-3.5 w-3.5" />
              {submittingTurn ? 'Checking...' : 'Send Message'}
            </button>
          </div>
        </form>
      )}

      {loadingCalls ? (
        <LoadingState label="Loading collection conversations..." />
      ) : calls.length === 0 ? (
        <EmptyState
          title="No conversations recorded yet"
          description="Send a customer or collection agent message above to inspect policy checks in context."
        />
      ) : (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12 items-start">
          {/* Conversation Inbox */}
          <div className="lg:col-span-4 rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] overflow-hidden">
            <div className="border-b border-[#E4E2DD] p-3.5 space-y-2.5">
              <div className="relative">
                <Search className="absolute left-3 top-2.5 h-3.5 w-3.5 text-[#64748B]" />
                <input
                  type="text"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Search conversation..."
                  className="w-full rounded-md border border-[#E4E2DD] bg-[#F9F8F6] pl-8 pr-3 py-1.5 text-xs text-[#0F172A] focus:border-[#1E3A8A] focus:bg-[#FFFFFF] focus:outline-none"
                />
              </div>
              <div className="flex items-center gap-1.5">
                {['ALL', 'ACTIVE', 'ESCALATED'].map((st) => (
                  <button
                    key={st}
                    type="button"
                    onClick={() => setStatusFilter(st)}
                    className={`rounded-md px-2.5 py-1 text-[11px] font-medium transition-colors ${
                      statusFilter === st
                        ? 'bg-[#EFF4FF] text-[#1E3A8A] border border-[#C7D7FE]'
                        : 'bg-[#F9F8F6] text-[#64748B] hover:text-[#0F172A] border border-transparent'
                    }`}
                  >
                    {st === 'ALL' ? 'All' : st === 'ACTIVE' ? 'Active' : 'Escalated'}
                  </button>
                ))}
              </div>
            </div>

            <div className="max-h-[640px] divide-y divide-[#EFECE7] overflow-y-auto">
              {filteredCalls.map((c) => {
                const selected = c.call_id === selectedCallId;
                return (
                  <button
                    key={c.call_id}
                    type="button"
                    onClick={() => selectCall(c.call_id)}
                    className={`w-full text-left px-4 py-3.5 transition-colors ${
                      selected ? 'bg-[#EFF4FF]/70 border-l-2 border-l-[#1E3A8A]' : 'hover:bg-[#F9F8F6]'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs font-medium text-[#0F172A] truncate">{c.call_id}</span>
                      <span
                        className={`rounded px-2 py-0.5 text-[10px] font-semibold uppercase ${
                          c.status === 'ESCALATED'
                            ? 'bg-[#FFF7ED] text-[#9A3412]'
                            : 'bg-[#F0FDF4] text-[#166534]'
                        }`}
                      >
                        {c.status}
                      </span>
                    </div>
                    <div className="mt-1.5 flex items-center justify-between text-[11px] text-[#64748B] tabular-nums">
                      <span>{c.total_events} messages</span>
                      <span className={c.violation_count > 0 ? 'font-medium text-[#991B1B]' : ''}>
                        {c.violation_count} flagged
                      </span>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Right Panel: Conversation Timeline (Level 1 -> Level 2 -> Level 3) */}
          <div className="lg:col-span-8 rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] overflow-hidden">
            {loadingDetail ? (
              <LoadingState label="Loading conversation timeline..." />
            ) : !callDetail ? (
              <EmptyState
                title="Select a conversation"
                description="Choose a call on the left to inspect customer and agent messages."
              />
            ) : (
              <div>
                <div className="border-b border-[#E4E2DD] bg-[#F9F8F6]/70 px-5 py-3.5 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h2 className="font-mono text-sm font-semibold text-[#0F172A]">{callDetail.call.call_id}</h2>
                    <p className="mt-0.5 text-xs text-[#64748B] tabular-nums">
                      Customer verification:{' '}
                      <span className="font-medium text-[#0F172A]">{callDetail.call.auth_state}</span> ·{' '}
                      {callDetail.call.total_events} messages · {callDetail.call.blocked_count} blocked
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    {callDetail.call.opt_out_requested && (
                      <span className="rounded border border-[#FED7AA] bg-[#FFF7ED] px-2 py-0.5 text-[11px] font-medium text-[#9A3412]">
                        Do-Not-Call Opt-Out
                      </span>
                    )}
                    {callDetail.call.escalation_requested && (
                      <span className="rounded border border-[#FED7AA] bg-[#FFF7ED] px-2 py-0.5 text-[11px] font-medium text-[#9A3412]">
                        Supervisor Requested
                      </span>
                    )}
                  </div>
                </div>

                <div className="p-5 space-y-4">
                  {callDetail.turns.map((turn) => {
                    const isCustomer = turn.speaker === 'customer';
                    const audit = callAudits[turn.event_id];
                    const decisionOpen = !!expandedDecision[turn.event_id];
                    const techOpen = !!expandedTechnical[turn.event_id];
                    const primaryCat = audit?.triggered_rules[0]?.category || turn.nlp_label;

                    return (
                      <div
                        key={turn.event_id}
                        className={`rounded-lg border p-4 ${
                          isCustomer
                            ? 'border-[#DBEAFE] bg-[#F8FAFF] mr-0 sm:mr-10'
                            : turn.intervention_action === 'BLOCK'
                            ? 'border-[#FECACA] bg-[#FEF2F2]/35 ml-0 sm:ml-6'
                            : 'border-[#E4E2DD] bg-[#FFFFFF] ml-0 sm:ml-6'
                        }`}
                      >
                        {/* Level 1: Who spoke, what was said, decision badge, plain reason */}
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <span
                              className={`inline-flex h-6 w-6 items-center justify-center rounded-md ${
                                isCustomer ? 'bg-[#EFF4FF] text-[#1E3A8A]' : 'bg-[#F1F5F9] text-[#334155]'
                              }`}
                            >
                              {isCustomer ? <User className="h-3.5 w-3.5" /> : <Headphones className="h-3.5 w-3.5" />}
                            </span>
                            <span className="text-xs font-semibold text-[#0F172A]">
                              {isCustomer ? 'Customer' : 'Collection Agent'}
                            </span>
                            <span className="text-[11px] text-[#64748B] tabular-nums">
                              {new Date(turn.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                            </span>
                          </div>
                          {!isCustomer && <DecisionBadge action={turn.intervention_action} compact />}
                        </div>

                        <p className="mt-2.5 text-[13px] leading-relaxed text-[#0F172A]">{turn.text}</p>

                        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-[#EFECE7] pt-2.5">
                          {isCustomer ? (
                            <p className="flex items-center gap-1.5 text-xs text-[#475569]">
                              <MessageSquare className="h-3.5 w-3.5 shrink-0 text-[#1E3A8A]" />
                              Recorded in conversation context.
                            </p>
                          ) : (
                            <p className="flex items-center gap-1.5 text-xs text-[#475569]">
                              {turn.intervention_action && turn.intervention_action !== 'ALLOW' && (
                                <ShieldAlert className="h-3.5 w-3.5 shrink-0 text-[#991B1B]" />
                              )}
                              {explainInterventionPlain(turn.intervention_action, primaryCat)}
                            </p>
                          )}

                          {!isCustomer && (
                            <button
                              type="button"
                              onClick={() =>
                                setExpandedDecision((p) => ({ ...p, [turn.event_id]: !p[turn.event_id] }))
                              }
                              className="inline-flex items-center gap-1 text-[11px] font-medium text-[#1E3A8A] hover:underline"
                            >
                              {decisionOpen ? 'Hide decision details' : 'Decision details'}
                              {decisionOpen ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                            </button>
                          )}
                        </div>

                        {/* Level 2: Triggered policy, plain explanation, evidence, conversation context */}
                        {!isCustomer && decisionOpen && (
                          <div className="mt-3 rounded-md border border-[#E4E2DD] bg-[#F9F8F6] p-3.5 text-xs space-y-2.5">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div>
                                <span className="font-medium text-[#0F172A]">Policy check: </span>
                                <span className="text-[#475569]">
                                  {audit?.triggered_rules.length
                                    ? audit.triggered_rules
                                        .map((rf) => `${formatCategoryLabel(rf.category)} (${rf.reason})`)
                                        .join('; ')
                                    : formatCategoryLabel(turn.nlp_label)}
                                </span>
                              </div>
                              <span className="text-[11px] text-[#64748B]">
                                Verification: {turn.auth_state}
                              </span>
                            </div>

                            {audit?.triggered_rules.some((rf) => rf.matched_evidence) && (
                              <div className="text-[11px] text-[#475569]">
                                <span className="font-medium text-[#0F172A]">Matched evidence: </span>
                                <span className="font-mono">
                                  {audit.triggered_rules
                                    .map((rf) => rf.matched_evidence)
                                    .filter(Boolean)
                                    .join(', ')}
                                </span>
                              </div>
                            )}

                            <div className="border-t border-[#E4E2DD] pt-2">
                              <button
                                type="button"
                                onClick={() =>
                                  setExpandedTechnical((p) => ({ ...p, [turn.event_id]: !p[turn.event_id] }))
                                }
                                className="inline-flex items-center gap-1 text-[11px] font-medium text-[#64748B] hover:text-[#0F172A]"
                              >
                                {techOpen ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                                {techOpen ? 'Hide technical details' : 'Technical details'}
                              </button>

                              {/* Level 3: Classification, confidence, model version, policy IDs, event ID, latency */}
                              {techOpen && (
                                <div className="mt-2 grid grid-cols-1 gap-1.5 sm:grid-cols-2 text-[11px] text-[#475569]">
                                  <div>
                                    Classification: <span className="font-mono text-[#0F172A]">{turn.nlp_label || 'none'}</span>
                                  </div>
                                  <div>
                                    Confidence:{' '}
                                    <span className="font-mono text-[#0F172A] tabular-nums">
                                      {turn.nlp_confidence !== null ? `${(turn.nlp_confidence * 100).toFixed(1)}%` : '—'}
                                    </span>
                                  </div>
                                  <div>
                                    Policy IDs:{' '}
                                    <span className="font-mono text-[#0F172A]">
                                      {turn.triggered_policies.length ? turn.triggered_policies.join(', ') : 'None'}
                                    </span>
                                  </div>
                                  <div>
                                    Event ID: <span className="font-mono text-[#0F172A]">{turn.event_id}</span>
                                  </div>
                                  {audit && (
                                    <>
                                      <div>
                                        Active model: <span className="font-mono text-[#0F172A]">{audit.model_version}</span>
                                      </div>
                                      <div>
                                        Processing time:{' '}
                                        <span className="font-mono text-[#0F172A] tabular-nums">
                                          {audit.evaluation_duration_ms.toFixed(1)} ms
                                        </span>
                                      </div>
                                    </>
                                  )}
                                </div>
                              )}
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
