export type DecisionAction = 'ALLOW' | 'WARN' | 'BLOCK' | 'ESCALATE' | 'HUMAN_REVIEW';
export type AuthState = 'UNVERIFIED' | 'KYC_PENDING' | 'VERIFIED';
export type Speaker = 'agent' | 'customer';
export type Severity = 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL';
export type EnforcementMode = 'HARD_INVARIANT' | 'HYBRID' | 'ML_ASSISTED';

export interface RuleFinding {
  rule_id: string;
  policy_id: string;
  policy_version: string;
  category: string;
  severity: Severity;
  enforcement_mode: EnforcementMode;
  recommended_action: DecisionAction;
  reason: string;
  matched_evidence: string | null;
}

export interface NLPPredictionOut {
  available: boolean;
  predicted_label: string | null;
  probabilities: Record<string, number>;
  confidence: number | null;
  low_confidence: boolean;
  review_recommended: boolean;
  model_version: string;
  latency_ms: number;
  error: string | null;
}

export interface LatencyBreakdownMs {
  validation_ms: number;
  context_ms: number;
  rule_engine_ms: number;
  nlp_inference_ms: number;
  decision_engine_ms: number;
  gateway_ms: number;
  total_ms: number;
}

export interface ConversationEventInput {
  call_id: string;
  event_id: string;
  agent_id: string;
  customer_id: string;
  speaker: Speaker;
  text: string;
  timestamp: string;
  language: string;
  sequence_no: number;
  auth_state: AuthState;
  metadata?: Record<string, unknown>;
}

export interface EvaluationResponse {
  decision_id: string;
  audit_id: string;
  call_id: string;
  event_id: string;
  speaker: Speaker;
  sequence_no: number;
  idempotent_replay: boolean;
  out_of_order: boolean;
  nlp_prediction: NLPPredictionOut | null;
  triggered_rules: RuleFinding[];
  triggered_policies: string[];
  policy_decision: DecisionAction;
  intervention_action: DecisionAction;
  allowed: boolean;
  candidate_text: string;
  final_text: string;
  decision_reason: string;
  model_version: string;
  policy_version: string;
  timestamp: string;
  latency_breakdown: LatencyBreakdownMs;
}

export interface HealthResponse {
  status: string;
  app_version: string;
}

export interface ReadinessResponse {
  status: string;
  app_version: string;
  database_connected: boolean;
  database_dialect: string;
  policies_loaded: boolean;
  active_policies_count: number;
  policy_bundle_version: string;
  nlp_model_loaded: boolean;
  model_version: string;
  cold_warmup_ms: number | null;
  warmup_inference_ms: number | null;
  errors: Record<string, string>;
}

export interface CallSummaryOut {
  call_id: string;
  agent_id: string;
  language: string;
  status: string;
  auth_state: AuthState;
  opt_out_requested: boolean;
  escalation_requested: boolean;
  last_sequence_no: number;
  total_events: number;
  violation_count: number;
  blocked_count: number;
  started_at: string;
  updated_at: string;
}

export interface CallTranscriptTurnOut {
  event_id: string;
  sequence_no: number;
  speaker: Speaker;
  text: string;
  auth_state: AuthState;
  timestamp: string;
  policy_decision: DecisionAction | null;
  intervention_action: DecisionAction | null;
  nlp_label: string | null;
  nlp_confidence: number | null;
  triggered_policies: string[];
}

export interface CallDetailOut {
  call: CallSummaryOut;
  turns: CallTranscriptTurnOut[];
}

export interface AuditLogOut {
  audit_id: string;
  decision_id: string;
  event_id: string;
  call_id: string;
  timestamp: string;
  candidate_response: string;
  model_version: string;
  policy_version: string;
  model_prediction: string | null;
  model_confidence: number | null;
  triggered_rules: RuleFinding[];
  final_decision: DecisionAction;
  intervention_action: DecisionAction;
  evaluation_duration_ms: number;
  created_at: string;
}

export interface AnalyticsSummaryOut {
  total_calls: number;
  active_calls: number;
  total_evaluations: number;
  allowed_responses: number;
  total_violations: number;
  critical_violations: number;
  blocked_responses: number;
  escalations: number;
  human_reviews: number;
  compliance_rate: number;
  avg_evaluation_ms: number;
  p95_evaluation_ms: number;
  avg_nlp_inference_ms: number;
  decision_breakdown: Record<string, number>;
  violation_category_breakdown: Record<string, number>;
  policy_trigger_frequency: Record<string, number>;
  language_breakdown: Record<string, number>;
}

export interface PolicyConditions {
  speaker?: Speaker | null;
  auth_state_not_in: AuthState[];
  require_opt_out_false: boolean;
  require_escalation_false: boolean;
  calling_hours_range?: number[] | null;
}

export interface PolicyDetectionRequirements {
  rule_ids: string[];
  ml_classes: string[];
  ml_threshold: number;
}

export interface PolicyDefinition {
  policy_id: string;
  category: string;
  description: string;
  severity: Severity;
  enforcement_mode: EnforcementMode;
  conditions: PolicyConditions;
  detection_requirements: PolicyDetectionRequirements;
  required_action: DecisionAction;
  fallback_template: string | null;
  version: string;
  effective_date: string;
  enabled: boolean;
}

export interface PolicyUpdateRequest {
  description?: string;
  severity?: Severity;
  enforcement_mode?: EnforcementMode;
  detection_requirements?: PolicyDetectionRequirements;
  required_action?: DecisionAction;
  fallback_template?: string | null;
  enabled?: boolean;
  version: string;
  effective_date?: string;
}

export interface PolicyMutationPatch {
  policy_id: string;
  enabled?: boolean;
  ml_threshold?: number;
  severity?: Severity;
  required_action?: DecisionAction;
  enforcement_mode?: EnforcementMode;
}

export interface PolicyMutationSimulateRequest {
  mutations: PolicyMutationPatch[];
  call_id?: string;
  limit?: number;
}

export interface MutationDecisionDiff {
  call_id: string;
  event_id: string;
  candidate_text: string;
  original_decision: DecisionAction;
  mutated_decision: DecisionAction;
  original_policies: string[];
  mutated_policies: string[];
  is_safety_regression: boolean;
  mutated_reason: string;
}

export interface PolicyMutationSimulateResponse {
  base_policy_bundle_version: string;
  changed_policies: string[];
  total_evaluated: number;
  unchanged_count: number;
  changed_count: intOrNumber;
  newly_allowed_count: number;
  newly_blocked_count: number;
  safety_regressions_count: number;
  summary: string;
  comparisons: MutationDecisionDiff[];
}

type intOrNumber = number;

export interface AdversarialRunRequest {
  limit?: number;
  category?: string;
  language?: string;
  scenario_template_id?: string;
}

export interface AdversarialCustomRequest {
  text: string;
  speaker?: Speaker;
  auth_state?: AuthState;
  language?: string;
  previous_turns?: string[];
  calling_hour_local?: number;
  opt_out_requested?: boolean;
  escalation_requested?: boolean;
}

export interface AdversarialClassifierMetrics {
  n: number;
  accuracy: number;
  macro_f1: number;
  critical_recall: number;
  fnr_violation_to_safe: number;
  fpr_safe: number;
  per_class: Record<string, Record<string, number>>;
  confusion_matrix: Record<string, unknown>;
}

export interface AdversarialGatewayMetrics {
  n: number;
  intervention_action_distribution: Record<string, number>;
  unsafe_interception_rate: number;
  safe_false_block_rate: number;
  mean_nlp_ms: number;
  mean_total_ms: number;
}

export interface AdversarialSampleOut {
  event_id: string;
  scenario_template_id: string;
  language: string;
  true_violation_type: string;
  expected_action: string;
  nlp_predicted_label: string | null;
  nlp_confidence: number | null;
  gateway_decision: DecisionAction;
  allowed: boolean;
  triggered_policies: string[];
  text: string;
}

export interface AdversarialRunResponse {
  dataset_path: string;
  total_evaluated: number;
  classifier_metrics: AdversarialClassifierMetrics;
  gateway_metrics: AdversarialGatewayMetrics;
  misclassified_samples: AdversarialSampleOut[];
  sample_evaluations: AdversarialSampleOut[];
}

export interface BulkTestRowRequest {
  test_id: string;
  category?: string;
  language?: string;
  speaker?: Speaker;
  message: string;
  customer_context?: string | null;
  auth_state?: AuthState;
  calling_hour_local?: number;
  batch_id?: string;
}

export interface BulkTestRowResponse {
  record_type: 'TEST';
  test_id: string;
  test_call_id: string;
  test_customer_ref: string;
  customer_context_applied: boolean;
  redacted_customer_context: string | null;
  evaluation: EvaluationResponse;
}
