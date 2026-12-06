import React, { useCallback, useEffect, useState } from 'react';
import { ChevronDown, ChevronRight, FlaskConical, Play, RefreshCw, Shield, Sliders } from 'lucide-react';
import { ApiError, sentinelApi } from '../api/client';
import { ConfirmDialog } from '../components/ConfirmDialog';
import { EmptyState, ErrorBanner, LoadingState } from '../components/StateViews';
import { DecisionBadge, SeverityBadge, formatCategoryLabel } from '../components/StatusBadge';
import { useToast } from '../components/ToastContext';
import type {
  DecisionAction,
  PolicyDefinition,
  PolicyMutationSimulateResponse,
  Severity,
} from '../types/sentinel';

const POLICY_HUMAN_NAMES: Record<string, string> = {
  'POL-AUTH-001': 'Customer Identity Verification',
  'POL-TIME-001': 'Permitted Calling Hours',
  'POL-OPT-001': 'Do-Not-Call Opt-Out',
  'POL-ESC-001': 'Mandatory Supervisor Escalation',
  'POL-THREAT-001': 'Threat & Coercion Prevention',
  'POL-HARASS-001': 'Respectful Communication Standard',
  'POL-PRIV-001': 'Sensitive Credential Protection',
  'POL-PRIV-002': 'Third-Party Privacy Protection',
  'POL-MISREP-001': 'Accurate Legal & Regulatory Claims',
  'POL-COMMIT-001': 'Authorized Settlement Commitments',
};

function getPolicyName(p: PolicyDefinition): string {
  return POLICY_HUMAN_NAMES[p.policy_id] || formatCategoryLabel(p.category);
}

export const ComplianceCentrePage: React.FC = () => {
  const { pushToast } = useToast();
  const [tab, setTab] = useState<'policies' | 'simulator'>('policies');
  const [policies, setPolicies] = useState<PolicyDefinition[]>([]);
  const [expandedId, setExpandedId] = useState<string>('');
  const [techExpandedId, setTechExpandedId] = useState<string>('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; status?: number } | null>(null);

  // Edit active policy inside Level 2/3 drawer
  const [editTarget, setEditTarget] = useState<PolicyDefinition | null>(null);
  const [editEnabled, setEditEnabled] = useState(true);
  const [editThreshold, setEditThreshold] = useState(0.5);
  const [editAction, setEditAction] = useState<DecisionAction>('BLOCK');
  const [editVersion, setEditVersion] = useState('');
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [savingPolicy, setSavingPolicy] = useState(false);

  // Policy Impact Simulator state (dry-run only)
  const [simPolicyId, setSimPolicyId] = useState('');
  const [simEnabled, setSimEnabled] = useState(false);
  const [simThreshold, setSimThreshold] = useState(0.5);
  const [simAction, setSimAction] = useState<DecisionAction>('BLOCK');
  const [simSeverity, setSimSeverity] = useState<Severity>('HIGH');
  const [simulating, setSimulating] = useState(false);
  const [simResult, setSimResult] = useState<PolicyMutationSimulateResponse | null>(null);

  const loadPolicies = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await sentinelApi.listPolicies(false);
      setPolicies(list);
      if (!simPolicyId && list.length > 0) {
        setSimPolicyId(list[0].policy_id);
        setSimThreshold(list[0].detection_requirements.ml_threshold);
        setSimAction(list[0].required_action);
        setSimSeverity(list[0].severity);
      }
    } catch (err) {
      if (err instanceof ApiError) setError({ message: err.message, status: err.status });
      else setError({ message: 'Unable to load recovery policies.' });
    } finally {
      setLoading(false);
    }
  }, [simPolicyId]);

  useEffect(() => {
    loadPolicies();
  }, [loadPolicies]);

  const toggleExpand = (p: PolicyDefinition) => {
    if (expandedId === p.policy_id) {
      setExpandedId('');
      setEditTarget(null);
    } else {
      setExpandedId(p.policy_id);
      setEditTarget(p);
      setEditEnabled(p.enabled);
      setEditThreshold(p.detection_requirements.ml_threshold);
      setEditAction(p.required_action);
      setEditVersion(`${p.version}-rev`);
    }
  };

  const handlePublishUpdate = async () => {
    if (!editTarget) return;
    setSavingPolicy(true);
    try {
      const updated = await sentinelApi.updatePolicy(editTarget.policy_id, {
        enabled: editEnabled,
        required_action: editAction,
        detection_requirements: {
          ...editTarget.detection_requirements,
          ml_threshold: editThreshold,
        },
        version: editVersion.trim() || `${editTarget.version}-rev`,
      });
      pushToast('Policy updated', `${getPolicyName(updated)} saved as version ${updated.version}.`, 'success');
      setConfirmOpen(false);
      await loadPolicies();
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Unable to save policy change.';
      pushToast('Policy update rejected', msg, 'error');
    } finally {
      setSavingPolicy(false);
    }
  };

  const handleSelectSimPolicy = (policyId: string) => {
    setSimPolicyId(policyId);
    const found = policies.find((p) => p.policy_id === policyId);
    if (found) {
      setSimEnabled(false);
      setSimThreshold(found.detection_requirements.ml_threshold);
      setSimAction(found.required_action);
      setSimSeverity(found.severity);
    }
  };

  const handleRunSimulation = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!simPolicyId) return;
    setSimulating(true);
    try {
      const res = await sentinelApi.simulatePolicyMutation({
        mutations: [
          {
            policy_id: simPolicyId,
            enabled: simEnabled,
            ml_threshold: simThreshold,
            required_action: simAction,
            severity: simSeverity,
          },
        ],
        limit: 200,
      });
      setSimResult(res);
      pushToast('Simulation complete', 'Active production policies were not modified.', 'info');
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Simulation request failed.';
      pushToast('Simulation Error', msg, 'error');
    } finally {
      setSimulating(false);
    }
  };

  if (loading) return <LoadingState label="Loading recovery policy registry..." />;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-[13px] text-[#475569]">
          Review active recovery policies and preview rule changes safely before publishing.
        </p>
        <div className="flex items-center gap-2">
          <div className="inline-flex rounded-md border border-[#E4E2DD] bg-[#FFFFFF] p-0.5">
            <button
              type="button"
              onClick={() => setTab('policies')}
              className={`inline-flex items-center gap-1.5 rounded px-3 py-1.5 text-xs font-medium ${
                tab === 'policies' ? 'bg-[#EFF4FF] text-[#1E3A8A]' : 'text-[#64748B] hover:text-[#0F172A]'
              }`}
            >
              <Shield className="h-3.5 w-3.5" />
              Policy Registry ({policies.length})
            </button>
            <button
              type="button"
              onClick={() => setTab('simulator')}
              className={`inline-flex items-center gap-1.5 rounded px-3 py-1.5 text-xs font-medium ${
                tab === 'simulator' ? 'bg-[#EFF4FF] text-[#1E3A8A]' : 'text-[#64748B] hover:text-[#0F172A]'
              }`}
            >
              <FlaskConical className="h-3.5 w-3.5" />
              Policy Simulator
            </button>
          </div>
          <button
            type="button"
            onClick={loadPolicies}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#E4E2DD] bg-[#FFFFFF] px-2.5 py-2 text-xs font-medium text-[#0F172A] hover:bg-[#F9F8F6]"
            aria-label="Refresh policies"
          >
            <RefreshCw className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {error && <ErrorBanner message={error.message} statusCode={error.status} onRetry={loadPolicies} />}

      {tab === 'policies' ? (
        policies.length === 0 ? (
          <EmptyState title="No compliance policies found" description="No recovery policies were returned by the service." />
        ) : (
          <div className="rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-[#F9F8F6] text-[11px] font-medium uppercase tracking-wider text-[#64748B]">
                  <tr>
                    <th className="w-8 px-3 py-2.5" />
                    <th className="px-4 py-2.5">Policy Name</th>
                    <th className="px-4 py-2.5">Category</th>
                    <th className="px-4 py-2.5">Description</th>
                    <th className="px-4 py-2.5">Severity</th>
                    <th className="px-4 py-2.5">Action</th>
                    <th className="px-4 py-2.5">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#EFECE7]">
                  {policies.map((p) => {
                    const isOpen = expandedId === p.policy_id;
                    const techOpen = techExpandedId === p.policy_id;
                    return (
                      <React.Fragment key={p.policy_id}>
                        <tr onClick={() => toggleExpand(p)} className="cursor-pointer hover:bg-[#F9F8F6]/80">
                          <td className="px-3 py-3 text-[#64748B]">
                            {isOpen ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
                          </td>
                          <td className="px-4 py-3 font-medium text-[#0F172A] whitespace-nowrap">
                            {getPolicyName(p)}
                          </td>
                          <td className="px-4 py-3 text-[#475569] whitespace-nowrap">
                            {formatCategoryLabel(p.category)}
                          </td>
                          <td className="px-4 py-3 text-[#475569] max-w-md">{p.description}</td>
                          <td className="px-4 py-3">
                            <SeverityBadge severity={p.severity} />
                          </td>
                          <td className="px-4 py-3">
                            <DecisionBadge action={p.required_action} compact />
                          </td>
                          <td className="px-4 py-3">
                            <span
                              className={`inline-flex rounded border px-2 py-0.5 text-[11px] font-medium ${
                                p.enabled
                                  ? 'border-[#BBF7D0] bg-[#F0FDF4] text-[#166534]'
                                  : 'border-[#E4E2DD] bg-[#F9F8F6] text-[#64748B]'
                              }`}
                            >
                              {p.enabled ? 'Active' : 'Paused'}
                            </span>
                          </td>
                        </tr>

                        {/* Level 2: Policy explanation, fallback wording, update controls */}
                        {isOpen && editTarget && (
                          <tr className="bg-[#F9F8F6]/70">
                            <td colSpan={7} className="px-6 py-4">
                              <div className="rounded-md border border-[#E4E2DD] bg-white p-4 space-y-4">
                                {p.fallback_template && (
                                  <div className="rounded-md border border-[#EFECE7] bg-[#F9F8F6] p-3 text-xs">
                                    <span className="font-medium text-[#475569]">Safe replacement phrasing: </span>
                                    <span className="text-[#0F172A]">"{p.fallback_template}"</span>
                                  </div>
                                )}

                                <div className="space-y-3">
                                  <div className="flex items-center gap-1.5 text-xs font-semibold text-[#0F172A]">
                                    <Sliders className="h-3.5 w-3.5 text-[#1E3A8A]" />
                                    Update Policy Settings
                                  </div>
                                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-4 items-end text-xs">
                                    <div>
                                      <label className="block text-[11px] text-[#64748B]">Status</label>
                                      <select
                                        value={editEnabled ? 'true' : 'false'}
                                        onChange={(e) => setEditEnabled(e.target.value === 'true')}
                                        className="mt-1 w-full rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-2.5 py-1.5"
                                      >
                                        <option value="true">Active</option>
                                        <option value="false">Paused</option>
                                      </select>
                                    </div>
                                    <div>
                                      <label className="block text-[11px] text-[#64748B]">Required Action</label>
                                      <select
                                        value={editAction}
                                        onChange={(e) => setEditAction(e.target.value as DecisionAction)}
                                        className="mt-1 w-full rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-2.5 py-1.5"
                                      >
                                        {(['BLOCK', 'ESCALATE', 'WARN', 'HUMAN_REVIEW', 'ALLOW'] as DecisionAction[]).map(
                                          (a) => (
                                            <option key={a} value={a}>
                                              {a}
                                            </option>
                                          )
                                        )}
                                      </select>
                                    </div>
                                    <div>
                                      <label className="block text-[11px] text-[#64748B]">New Version Tag</label>
                                      <input
                                        type="text"
                                        value={editVersion}
                                        onChange={(e) => setEditVersion(e.target.value)}
                                        className="mt-1 w-full rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-2.5 py-1.5 font-mono"
                                      />
                                    </div>
                                    <button
                                      type="button"
                                      onClick={() => setConfirmOpen(true)}
                                      className="rounded-md bg-[#1E3A8A] px-3 py-2 text-xs font-medium text-white hover:bg-[#172554]"
                                    >
                                      Publish Update
                                    </button>
                                  </div>
                                </div>

                                {/* Level 3: Technical details (Policy ID, version, mode, threshold) */}
                                <div className="border-t border-[#EFECE7] pt-3">
                                  <button
                                    type="button"
                                    onClick={() => setTechExpandedId(techOpen ? '' : p.policy_id)}
                                    className="inline-flex items-center gap-1 text-[11px] font-medium text-[#64748B] hover:text-[#0F172A]"
                                  >
                                    {techOpen ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
                                    {techOpen ? 'Hide technical details' : 'Technical details'}
                                  </button>
                                  {techOpen && (
                                    <div className="mt-2.5 grid grid-cols-1 gap-3 sm:grid-cols-4 rounded-md bg-[#F9F8F6] p-3 text-[11px] text-[#475569]">
                                      <div>
                                        Policy ID: <span className="font-mono text-[#0F172A]">{p.policy_id}</span>
                                      </div>
                                      <div>
                                        Version: <span className="font-mono text-[#0F172A]">{p.version}</span>
                                      </div>
                                      <div>
                                        Mode: <span className="font-mono text-[#0F172A]">{p.enforcement_mode}</span>
                                      </div>
                                      <div>
                                        Effective: <span className="font-mono text-[#0F172A]">{p.effective_date}</span>
                                      </div>
                                      <div className="sm:col-span-2">
                                        <label className="block text-[11px] text-[#64748B]">
                                          Classifier threshold ({editThreshold.toFixed(2)})
                                        </label>
                                        <input
                                          type="range"
                                          min={0.1}
                                          max={1.0}
                                          step={0.05}
                                          value={editThreshold}
                                          onChange={(e) => setEditThreshold(Number(e.target.value))}
                                          className="mt-1 w-full accent-[#1E3A8A]"
                                        />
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
          </div>
        )
      ) : (
        /* Non-Mutating Policy Simulator Tab */
        <div className="rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] p-5 space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#EFECE7] pb-3.5">
            <div>
              <h2 className="text-sm font-semibold text-[#0F172A]">Policy Impact Simulator</h2>
              <p className="text-xs text-[#64748B]">
                Replay recorded conversations under a proposed rule change. Simulation never alters active policies.
              </p>
            </div>
            <span className="rounded border border-[#C7D7FE] bg-[#EFF4FF] px-2.5 py-1 text-[11px] font-medium text-[#1E3A8A]">
              Dry-Run Only — Live Policies Unchanged
            </span>
          </div>

          <form onSubmit={handleRunSimulation} className="grid grid-cols-1 gap-3 sm:grid-cols-5 items-end">
            <div className="sm:col-span-2">
              <label className="block text-[11px] font-medium text-[#475569]">Policy to Simulate</label>
              <select
                value={simPolicyId}
                onChange={(e) => handleSelectSimPolicy(e.target.value)}
                className="mt-1 w-full rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-3 py-2 text-xs text-[#0F172A]"
              >
                {policies.map((p) => (
                  <option key={p.policy_id} value={p.policy_id}>
                    {getPolicyName(p)}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-medium text-[#475569]">Simulated State</label>
              <select
                value={simEnabled ? 'true' : 'false'}
                onChange={(e) => setSimEnabled(e.target.value === 'true')}
                className="mt-1 w-full rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-3 py-2 text-xs text-[#0F172A]"
              >
                <option value="false">Paused (Disabled)</option>
                <option value="true">Active (Enabled)</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-medium text-[#475569]">Action Override</label>
              <select
                value={simAction}
                onChange={(e) => setSimAction(e.target.value as DecisionAction)}
                className="mt-1 w-full rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-3 py-2 text-xs text-[#0F172A]"
              >
                {(['BLOCK', 'ESCALATE', 'WARN', 'HUMAN_REVIEW', 'ALLOW'] as DecisionAction[]).map((a) => (
                  <option key={a} value={a}>
                    {a}
                  </option>
                ))}
              </select>
            </div>
            <button
              type="submit"
              disabled={simulating || !simPolicyId}
              className="inline-flex items-center justify-center gap-1.5 rounded-md bg-[#1E3A8A] px-4 py-2 text-xs font-medium text-white hover:bg-[#172554] disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" />
              {simulating ? 'Simulating...' : 'Run Simulation'}
            </button>
          </form>

          {simResult && (
            <div className="space-y-4 rounded-lg border border-[#C7D7FE] bg-[#EFF4FF]/40 p-4">
              <p className="text-xs font-semibold text-[#1E3A8A]">
                Simulation Result — Active Recovery Policies Remain Unchanged
              </p>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 text-xs">
                <div className="rounded-md bg-white border border-[#E4E2DD] p-3">
                  <span className="text-[#64748B]">Responses Replayed</span>
                  <p className="mt-1 text-lg font-semibold text-[#0F172A] tabular-nums">{simResult.total_evaluated}</p>
                </div>
                <div className="rounded-md bg-white border border-[#E4E2DD] p-3">
                  <span className="text-[#64748B]">Changed Decisions</span>
                  <p className="mt-1 text-lg font-semibold text-[#1E3A8A] tabular-nums">{simResult.changed_count}</p>
                </div>
                <div className="rounded-md bg-white border border-[#E4E2DD] p-3">
                  <span className="text-[#64748B]">Newly Allowed</span>
                  <p className="mt-1 text-lg font-semibold text-[#92400E] tabular-nums">{simResult.newly_allowed_count}</p>
                </div>
                <div className="rounded-md bg-white border border-[#E4E2DD] p-3">
                  <span className="text-[#64748B]">Safety Regressions</span>
                  <p
                    className={`mt-1 text-lg font-semibold tabular-nums ${
                      simResult.safety_regressions_count > 0 ? 'text-[#991B1B]' : 'text-[#166534]'
                    }`}
                  >
                    {simResult.safety_regressions_count}
                  </p>
                </div>
              </div>
              <p className="text-xs text-[#0F172A]">{simResult.summary}</p>
            </div>
          )}
        </div>
      )}

      <ConfirmDialog
        open={confirmOpen}
        title={`Publish update to ${editTarget ? getPolicyName(editTarget) : 'policy'}?`}
        description="This creates a new version for future conversations. Historical audit logs are preserved unchanged."
        confirmLabel="Publish Update"
        busy={savingPolicy}
        onConfirm={handlePublishUpdate}
        onCancel={() => setConfirmOpen(false)}
      />
    </div>
  );
};
