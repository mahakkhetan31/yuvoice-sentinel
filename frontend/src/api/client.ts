import type {
  AdversarialCustomRequest,
  AdversarialRunRequest,
  AdversarialRunResponse,
  AnalyticsSummaryOut,
  AuditLogOut,
  BulkTestRowRequest,
  BulkTestRowResponse,
  CallDetailOut,
  CallSummaryOut,
  ConversationEventInput,
  DecisionAction,
  EvaluationResponse,
  HealthResponse,
  PolicyDefinition,
  PolicyMutationSimulateRequest,
  PolicyMutationSimulateResponse,
  PolicyUpdateRequest,
  ReadinessResponse,
} from '../types/sentinel';

const BASE_URL_STORAGE_KEY = 'sentinel_backend_base_url';

export class ApiError extends Error {
  status: number;
  errorType?: string;

  constructor(message: string, status: number, errorType?: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.errorType = errorType;
  }
}

export function getStoredBaseUrl(): string {
  try {
    const saved = window.localStorage.getItem(BASE_URL_STORAGE_KEY);
    if (saved !== null) return saved.trim().replace(/\/+$/, '');
  } catch {
    // Ignore storage access restriction
  }
  const envUrl = import.meta.env.VITE_API_BASE_URL as string | undefined;
  return envUrl ? envUrl.trim().replace(/\/+$/, '') : '';
}

export function setStoredBaseUrl(url: string): void {
  const clean = url.trim().replace(/\/+$/, '');
  try {
    window.localStorage.setItem(BASE_URL_STORAGE_KEY, clean);
  } catch {
    // Ignore storage access restriction
  }
}

class SentinelApiClient {
  private sessionApiKey = '';

  setSessionApiKey(key: string): void {
    this.sessionApiKey = key.trim();
  }

  hasSessionApiKey(): boolean {
    return this.sessionApiKey.length > 0;
  }

  private buildUrl(path: string, query?: Record<string, string | number | boolean | undefined | null>): string {
    const base = getStoredBaseUrl();
    const qs = new URLSearchParams();
    if (query) {
      for (const [k, v] of Object.entries(query)) {
        if (v !== undefined && v !== null && v !== '') {
          qs.set(k, String(v));
        }
      }
    }
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return `${base}${path}${suffix}`;
  }

  private async request<T>(
    path: string,
    options: RequestInit = {},
    query?: Record<string, string | number | boolean | undefined | null>,
    allowStatusCodes: number[] = []
  ): Promise<{ data: T; status: number }> {
    const headers = new Headers(options.headers || {});
    if (options.body && !headers.has('Content-Type')) {
      headers.set('Content-Type', 'application/json');
    }
    if (this.sessionApiKey) {
      headers.set('X-API-Key', this.sessionApiKey);
    }

    let response: Response;
    try {
      response = await fetch(this.buildUrl(path, query), {
        ...options,
        headers,
      });
    } catch {
      throw new ApiError(
        'Unable to reach the SENTINEL backend service. Verify that FastAPI is running and reachable.',
        0,
        'network_unreachable'
      );
    }

    const rawText = await response.text();
    let parsed: unknown = null;
    if (rawText) {
      try {
        parsed = JSON.parse(rawText);
      } catch {
        parsed = { detail: rawText };
      }
    }

    if (!response.ok && !allowStatusCodes.includes(response.status)) {
      const errObj = (parsed && typeof parsed === 'object' ? parsed : {}) as {
        detail?: unknown;
        error_type?: string;
      };
      const detail =
        typeof errObj.detail === 'string'
          ? errObj.detail
          : Array.isArray(errObj.detail)
          ? errObj.detail.map((item) => JSON.stringify(item)).join('; ')
          : `Request failed with HTTP ${response.status}`;
      throw new ApiError(detail, response.status, errObj.error_type);
    }

    return { data: parsed as T, status: response.status };
  }

  async getHealth(): Promise<HealthResponse> {
    const { data } = await this.request<HealthResponse>('/health');
    return data;
  }

  async getReady(): Promise<{ data: ReadinessResponse; httpStatus: number }> {
    const { data, status } = await this.request<ReadinessResponse>('/ready', {}, undefined, [503]);
    return { data, httpStatus: status };
  }

  async getAnalyticsSummary(): Promise<AnalyticsSummaryOut> {
    const { data } = await this.request<AnalyticsSummaryOut>('/api/v1/analytics/summary');
    return data;
  }

  async listCalls(params?: { status?: string; limit?: number; offset?: number }): Promise<CallSummaryOut[]> {
    const { data } = await this.request<CallSummaryOut[]>('/api/v1/calls', {}, params);
    return data;
  }

  async getCallDetail(callId: string): Promise<CallDetailOut> {
    const { data } = await this.request<CallDetailOut>(`/api/v1/calls/${encodeURIComponent(callId)}`);
    return data;
  }

  async ingestEvent(payload: ConversationEventInput): Promise<EvaluationResponse> {
    const { data } = await this.request<EvaluationResponse>('/api/v1/events/ingest', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    return data;
  }

  async evaluateGateway(payload: ConversationEventInput): Promise<EvaluationResponse> {
    const { data } = await this.request<EvaluationResponse>('/api/v1/gateway/evaluate', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    return data;
  }

  async listAuditLogs(params?: {
    call_id?: string;
    decision?: DecisionAction | '';
    intervention_action?: DecisionAction | '';
    policy_id?: string;
    start_time?: string;
    end_time?: string;
    limit?: number;
    offset?: number;
  }): Promise<AuditLogOut[]> {
    const { data } = await this.request<AuditLogOut[]>('/api/v1/audit', {}, params);
    return data;
  }

  async listPolicies(enabledOnly = false): Promise<PolicyDefinition[]> {
    const { data } = await this.request<PolicyDefinition[]>('/api/v1/policies', {}, {
      enabled_only: enabledOnly,
    });
    return data;
  }

  async updatePolicy(policyId: string, payload: PolicyUpdateRequest): Promise<PolicyDefinition> {
    const { data } = await this.request<PolicyDefinition>(
      `/api/v1/policies/${encodeURIComponent(policyId)}`,
      {
        method: 'PATCH',
        body: JSON.stringify(payload),
      }
    );
    return data;
  }

  async simulatePolicyMutation(
    payload: PolicyMutationSimulateRequest
  ): Promise<PolicyMutationSimulateResponse> {
    const { data } = await this.request<PolicyMutationSimulateResponse>(
      '/api/v1/policies/mutate/simulate',
      {
        method: 'POST',
        body: JSON.stringify(payload),
      }
    );
    return data;
  }

  async runAdversarialSuite(payload: AdversarialRunRequest): Promise<AdversarialRunResponse> {
    const { data } = await this.request<AdversarialRunResponse>('/api/v1/adversarial/run', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    return data;
  }

  async evaluateAdversarialCustom(payload: AdversarialCustomRequest): Promise<EvaluationResponse> {
    const { data } = await this.request<EvaluationResponse>('/api/v1/adversarial/custom', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    return data;
  }

  async evaluateBulkTestRow(payload: BulkTestRowRequest): Promise<BulkTestRowResponse> {
    const { data } = await this.request<BulkTestRowResponse>('/api/v1/adversarial/bulk-row', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    return data;
  }
}

export const sentinelApi = new SentinelApiClient();
