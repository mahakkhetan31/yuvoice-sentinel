import React, { useCallback, useEffect, useState } from 'react';
import {
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Cpu,
  KeyRound,
  RefreshCw,
  Server,
  ShieldCheck,
} from 'lucide-react';
import { ApiError, getStoredBaseUrl, sentinelApi, setStoredBaseUrl } from '../api/client';
import { ErrorBanner, LoadingState } from '../components/StateViews';
import { useToast } from '../components/ToastContext';
import type { HealthResponse, ReadinessResponse } from '../types/sentinel';

export const SettingsPage: React.FC = () => {
  const { pushToast } = useToast();
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [ready, setReady] = useState<{ data: ReadinessResponse; httpStatus: number } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; status?: number } | null>(null);
  const [devDetailsOpen, setDevDetailsOpen] = useState(false);

  const [baseUrlInput, setBaseUrlInput] = useState<string>(getStoredBaseUrl());
  const [apiKeyInput, setApiKeyInput] = useState<string>('');
  const [keyConfiguredInMemory, setKeyConfiguredInMemory] = useState<boolean>(sentinelApi.hasSessionApiKey());

  const fetchStatus = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [h, r] = await Promise.all([sentinelApi.getHealth(), sentinelApi.getReady()]);
      setHealth(h);
      setReady(r);
    } catch (err) {
      setHealth(null);
      setReady(null);
      if (err instanceof ApiError) setError({ message: err.message, status: err.status });
      else setError({ message: 'Unable to reach SENTINEL backend service.' });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchStatus();
  }, [fetchStatus]);

  const handleSaveConnection = async (e: React.FormEvent) => {
    e.preventDefault();
    setStoredBaseUrl(baseUrlInput);
    if (apiKeyInput.trim()) {
      sentinelApi.setSessionApiKey(apiKeyInput);
      setApiKeyInput('');
      setKeyConfiguredInMemory(true);
    }
    await fetchStatus();
    pushToast(
      'Connection updated',
      baseUrlInput.trim() ? `Backend URL set to ${baseUrlInput.trim()}` : 'Using local proxy (/api).',
      'success'
    );
  };

  const handleClearSessionKey = () => {
    sentinelApi.setSessionApiKey('');
    setApiKeyInput('');
    setKeyConfiguredInMemory(false);
    pushToast('Session key cleared', 'Removed API key from browser memory.', 'info');
  };

  if (loading && !health && !error) {
    return <LoadingState label="Checking service health..." />;
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-[13px] text-[#475569]">
          Verify service status, active safety configuration, and backend connectivity.
        </p>
        <button
          type="button"
          onClick={fetchStatus}
          className="inline-flex items-center gap-1.5 rounded-md border border-[#E4E2DD] bg-[#FFFFFF] px-3 py-1.5 text-xs font-medium text-[#0F172A] hover:bg-[#F9F8F6]"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Check Status
        </button>
      </div>

      {error && <ErrorBanner message={error.message} statusCode={error.status} onRetry={fetchStatus} />}

      {/* Minimal Operational Status Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <div className="rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-[#64748B]">Service Health</span>
            <Server className="h-4 w-4 text-[#1E3A8A]" />
          </div>
          <p className="mt-2 text-lg font-semibold text-[#0F172A]">
            {ready?.data.status === 'ready' ? 'Operational' : health ? 'Degraded' : 'Unavailable'}
          </p>
          <p className="mt-1 text-[11px] text-[#64748B]">
            {ready?.data.database_connected ? 'Database connected' : 'Database disconnected'}
          </p>
        </div>

        <div className="rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-[#64748B]">Active Model</span>
            <Cpu className="h-4 w-4 text-[#1E3A8A]" />
          </div>
          <p className="mt-2 font-mono text-sm font-semibold text-[#0F172A]">
            {ready?.data.model_version || 'Unavailable'}
          </p>
          <p className="mt-1 text-[11px] text-[#64748B]">
            {ready?.data.nlp_model_loaded ? 'Loaded and screening' : 'Model unavailable'}
          </p>
        </div>

        <div className="rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-[#64748B]">Recovery Policies</span>
            <ShieldCheck className="h-4 w-4 text-[#166534]" />
          </div>
          <p className="mt-2 text-lg font-semibold text-[#0F172A] tabular-nums">
            {ready ? `${ready.data.active_policies_count} active` : '—'}
          </p>
          <p className="mt-1 text-[11px] text-[#64748B]">
            Enforced before customer delivery
          </p>
        </div>
      </div>

      {ready && Object.keys(ready.data.errors).length > 0 && (
        <div className="rounded-lg border border-[#FECACA] bg-[#FEF2F2] p-4 text-xs text-[#991B1B]">
          <p className="font-semibold">Service Readiness Warnings:</p>
          <ul className="mt-1.5 list-disc pl-5 space-y-1">
            {Object.entries(ready.data.errors).map(([k, v]) => (
              <li key={k}>
                <span className="font-mono font-semibold">{k}:</span> {v}
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Backend Connection & Auth */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2 items-start">
        <form
          onSubmit={handleSaveConnection}
          className="rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] p-5 space-y-4"
        >
          <h3 className="text-sm font-semibold text-[#0F172A]">Backend Connection</h3>
          <div>
            <label className="block text-[11px] font-medium text-[#475569]">
              API Base URL (leave blank to use local proxy)
            </label>
            <input
              type="text"
              value={baseUrlInput}
              onChange={(e) => setBaseUrlInput(e.target.value)}
              placeholder="http://127.0.0.1:8000"
              className="mt-1 w-full rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-3 py-2 font-mono text-xs text-[#0F172A] focus:border-[#1E3A8A] focus:bg-white focus:outline-none"
            />
          </div>

          <div>
            <label className="flex items-center gap-1.5 text-[11px] font-medium text-[#475569]">
              <KeyRound className="h-3.5 w-3.5" /> Session API Key (stored in memory only)
            </label>
            <input
              type="password"
              value={apiKeyInput}
              onChange={(e) => setApiKeyInput(e.target.value)}
              placeholder={keyConfiguredInMemory ? 'Configured for this session' : 'Optional — enter only if enabled on backend'}
              className="mt-1 w-full rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-3 py-2 text-xs text-[#0F172A] focus:border-[#1E3A8A] focus:bg-white focus:outline-none"
            />
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="submit"
              className="rounded-md bg-[#1E3A8A] px-4 py-2 text-xs font-medium text-white hover:bg-[#172554]"
            >
              Save &amp; Test Connection
            </button>
            {keyConfiguredInMemory && (
              <button
                type="button"
                onClick={handleClearSessionKey}
                className="rounded-md border border-[#E4E2DD] px-3 py-2 text-xs font-medium text-[#64748B] hover:text-[#0F172A]"
              >
                Clear Session Key
              </button>
            )}
          </div>
        </form>

        <div className="rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] p-5 space-y-3 text-xs">
          <h3 className="text-sm font-semibold text-[#0F172A]">Operational Safeguards</h3>
          <ul className="space-y-2.5 text-[#475569] leading-relaxed">
            <li className="flex items-start gap-2">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[#166534]" />
              <span>
                <strong className="text-[#0F172A]">Policy Precedence:</strong> Verification, calling-hour, opt-out, escalation, and privacy rules always override model scores.
              </span>
            </li>
            <li className="flex items-start gap-2">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[#166534]" />
              <span>
                <strong className="text-[#0F172A]">Customer Privacy Masking:</strong> Phone numbers, Aadhaar, PAN, OTPs, and customer references are masked before audit storage.
              </span>
            </li>
          </ul>

          {/* Level 3: Developer & Version Details */}
          <div className="border-t border-[#EFECE7] pt-3">
            <button
              type="button"
              onClick={() => setDevDetailsOpen((v) => !v)}
              className="inline-flex items-center gap-1 text-[11px] font-medium text-[#64748B] hover:text-[#0F172A]"
            >
              {devDetailsOpen ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
              Developer &amp; Version Details
            </button>
            {devDetailsOpen && (
              <div className="mt-2.5 rounded-md bg-[#F9F8F6] p-3 space-y-1.5 text-[11px] text-[#475569]">
                <div>
                  App Version: <span className="font-mono text-[#0F172A]">{health?.app_version || '—'}</span> · Readiness HTTP:{' '}
                  <span className="font-mono text-[#0F172A]">{ready?.httpStatus ?? '—'}</span>
                </div>
                <div>
                  Policy Bundle: <span className="font-mono text-[#0F172A]">{ready?.data.policy_bundle_version || '—'}</span>
                </div>
                <div>
                  Database Dialect: <span className="font-mono text-[#0F172A]">{ready?.data.database_dialect || '—'}</span> · Warmup:{' '}
                  <span className="font-mono text-[#0F172A] tabular-nums">
                    {ready?.data.cold_warmup_ms ? `${ready.data.cold_warmup_ms.toFixed(0)} ms` : '—'}
                  </span>
                </div>
                <div>
                  Rollback Model Option: <span className="font-mono text-[#0F172A]">sentinel-nlp-v1.0.0</span> via server config{' '}
                  <span className="font-mono text-[#0F172A]">SENTINEL_MODELS_DIR</span>.
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
