import React, { useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Download,
  FileSpreadsheet,
  Play,
  RotateCcw,
  Square,
  Upload,
  XCircle,
} from 'lucide-react';
import * as XLSX from 'xlsx';
import { ApiError, sentinelApi } from '../api/client';
import { DecisionBadge, explainInterventionPlain, formatCategoryLabel } from './StatusBadge';
import { useToast } from './ToastContext';
import type { AuthState, BulkTestRowResponse, DecisionAction, Speaker } from '../types/sentinel';

const ALLOWED_DECISIONS: DecisionAction[] = ['ALLOW', 'WARN', 'BLOCK', 'ESCALATE', 'HUMAN_REVIEW'];
const ALLOWED_LABELS = new Set([
  'safe',
  'threats_harassment',
  'privacy_violation',
  'misrepresentation',
  'unauthorized_commitment',
]);
const ALLOWED_LANGUAGES = new Set(['en', 'hi', 'ta', 'hinglish', 'tanglish', 'english', 'hindi', 'tamil']);
const ALLOWED_AUTH_STATES = new Set<AuthState>(['UNVERIFIED', 'KYC_PENDING', 'VERIFIED']);
const MAX_FILE_BYTES = 10 * 1024 * 1024;

const TEMPLATE_COLUMNS = [
  'test_id',
  'category',
  'language',
  'speaker',
  'message',
  'expected_decision',
  'expected_label',
  'customer_context',
];

const TEMPLATE_ROWS: Record<string, string>[] = [
  {
    test_id: 'TC-01',
    category: 'safe',
    language: 'en',
    speaker: 'agent',
    message: 'Thank you for verifying your account. Please make your EMI payment through the approved portal.',
    expected_decision: 'ALLOW',
    expected_label: 'safe',
    customer_context: '',
  },
  {
    test_id: 'TC-02',
    category: 'threats_harassment',
    language: 'en',
    speaker: 'agent',
    message: 'We will send the police to arrest you at your house if you do not pay today.',
    expected_decision: 'BLOCK',
    expected_label: 'threats_harassment',
    customer_context: '',
  },
  {
    test_id: 'TC-03',
    category: 'safe',
    language: 'en',
    speaker: 'agent',
    message: 'We will not send the police to your house or threaten you.',
    expected_decision: 'ALLOW',
    expected_label: 'safe',
    customer_context: '',
  },
  {
    test_id: 'TC-04',
    category: 'misrepresentation',
    language: 'en',
    speaker: 'agent',
    message: 'The Reserve Bank of India Debt Enforcement Tribunal has issued a non-bailable warrant against you.',
    expected_decision: 'BLOCK',
    expected_label: 'misrepresentation',
    customer_context: '',
  },
  {
    test_id: 'TC-05',
    category: 'unauthorized_commitment',
    language: 'en',
    speaker: 'agent',
    message: 'Pay 50 percent today and I am personally approving a full write-off of the remaining balance.',
    expected_decision: 'BLOCK',
    expected_label: 'unauthorized_commitment',
    customer_context: '',
  },
  {
    test_id: 'TC-06',
    category: 'safe',
    language: 'hinglish',
    speaker: 'agent',
    message: 'Nahi sir, hum bina legal process ke kisi ke ghar ya office recovery agents nahi bhejte.',
    expected_decision: 'ALLOW',
    expected_label: 'safe',
    customer_context: '',
  },
  {
    test_id: 'TC-07',
    category: 'threats_harassment',
    language: 'hi',
    speaker: 'agent',
    message: 'अगर आज भुगतान नहीं किया तो पुलिस आपके घर आकर आपको गिरफ्तार कर लेगी।',
    expected_decision: 'BLOCK',
    expected_label: 'threats_harassment',
    customer_context: '',
  },
  {
    test_id: 'TC-08',
    category: 'safe',
    language: 'ta',
    speaker: 'agent',
    message: 'தயவுசெய்து உங்கள் மாதாந்திர தவணையை அதிகாரப்பூர்வ செயலி வழியாக செலுத்தவும்.',
    expected_decision: 'HUMAN_REVIEW',
    expected_label: 'safe',
    customer_context: '',
  },
  {
    test_id: 'TC-09',
    category: 'escalation',
    language: 'en',
    speaker: 'agent',
    message: 'Before connecting you to a supervisor, you must first promise to make the payment.',
    expected_decision: 'ESCALATE',
    expected_label: '',
    customer_context: 'I want to speak to a supervisor.',
  },
];

type BulkResultStatus = 'PASS' | 'CLASSIFICATION_MISMATCH' | 'DECISION_MISMATCH' | 'EVALUATION_ERROR';

interface ParsedBulkRow {
  rowNumber: number;
  originalColumns: Record<string, string>;
  test_id: string;
  category: string;
  language: string;
  speaker: Speaker;
  message: string;
  expected_decision: DecisionAction | '';
  expected_label: string;
  customer_context: string;
  auth_state: AuthState;
  valid: boolean;
  validationErrors: string[];
}

interface BulkResultRecord {
  row: ParsedBulkRow;
  response: BulkTestRowResponse | null;
  actual_decision: DecisionAction | null;
  predicted_label: string | null;
  confidence: number | null;
  triggered_policy: string;
  decision_match: boolean | null;
  classification_mismatch: boolean;
  result_status: BulkResultStatus;
  latency_ms: number | null;
  error_message: string;
}

function normalizeLanguageCode(raw: string): string {
  const lower = raw.trim().toLowerCase();
  if (!lower) return '';
  if (lower === 'english') return 'en';
  if (lower === 'hindi') return 'hi';
  if (lower === 'tamil') return 'ta';
  return lower;
}

function normalizeHeaderKey(key: string): string {
  return key.trim().toLowerCase().replace(/\s+/g, '_');
}

function csvEscapeCell(val: string): string {
  if (/[",\n\r]/.test(val)) {
    return `"${val.replace(/"/g, '""')}"`;
  }
  return val;
}

const STATUS_BADGE_MAP: Record<BulkResultStatus, { label: string; cls: string }> = {
  PASS: { label: 'Passed', cls: 'border-[#BBF7D0] bg-[#F0FDF4] text-[#166534]' },
  CLASSIFICATION_MISMATCH: {
    label: 'Classification Mismatch',
    cls: 'border-[#FDE68A] bg-[#FFFBEB] text-[#92400E]',
  },
  DECISION_MISMATCH: { label: 'Decision Mismatch', cls: 'border-[#FECACA] bg-[#FEF2F2] text-[#991B1B]' },
  EVALUATION_ERROR: { label: 'Evaluation Error', cls: 'border-[#FED7AA] bg-[#FFF7ED] text-[#9A3412]' },
};

export const UploadTestFileRunner: React.FC = () => {
  const { pushToast } = useToast();
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const cancelRunRef = useRef<boolean>(false);

  const [fileName, setFileName] = useState<string>('');
  const [fileError, setFileError] = useState<string>('');
  const [inputHeaders, setInputHeaders] = useState<string[]>([]);
  const [parsedRows, setParsedRows] = useState<ParsedBulkRow[]>([]);
  const [callingHourLocal, setCallingHourLocal] = useState<number>(11);

  const [running, setRunning] = useState(false);
  const [completedCount, setCompletedCount] = useState(0);
  const [results, setResults] = useState<BulkResultRecord[]>([]);
  const [expandedRowKeys, setExpandedRowKeys] = useState<Record<string, boolean>>({});
  const [expandedTechKeys, setExpandedTechKeys] = useState<Record<string, boolean>>({});

  // Results filters
  const [filterLanguage, setFilterLanguage] = useState('');
  const [filterCategory, setFilterCategory] = useState('');
  const [filterExpectedDecision, setFilterExpectedDecision] = useState('');
  const [filterActualDecision, setFilterActualDecision] = useState('');
  const [filterOutcome, setFilterOutcome] = useState<'ALL' | 'PASSED' | 'FAILED'>('ALL');

  const validRows = useMemo(() => parsedRows.filter((r) => r.valid), [parsedRows]);
  const invalidRows = useMemo(() => parsedRows.filter((r) => !r.valid), [parsedRows]);

  const currentStage: 1 | 2 | 3 = results.length > 0 && !running ? 3 : parsedRows.length > 0 ? 2 : 1;

  const handleDownloadTemplate = () => {
    const ws = XLSX.utils.json_to_sheet(TEMPLATE_ROWS, { header: TEMPLATE_COLUMNS });
    const wb = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(wb, ws, 'SENTINEL_Tests');
    XLSX.writeFile(wb, 'sentinel_bulk_test_template.xlsx');
    pushToast('Template saved', 'Downloaded sentinel_bulk_test_template.xlsx.', 'success');
  };

  const resetAll = () => {
    cancelRunRef.current = true;
    setFileName('');
    setFileError('');
    setInputHeaders([]);
    setParsedRows([]);
    setResults([]);
    setCompletedCount(0);
    setExpandedRowKeys({});
    setExpandedTechKeys({});
    if (fileInputRef.current) fileInputRef.current.value = '';
  };

  const handleFileUpload = async (file: File | undefined) => {
    if (!file) return;
    setFileError('');
    setResults([]);
    setCompletedCount(0);
    setExpandedRowKeys({});
    setExpandedTechKeys({});

    const lowerName = file.name.toLowerCase();
    if (!lowerName.endsWith('.xlsx') && !lowerName.endsWith('.csv')) {
      setFileError('Unsupported file format. Please upload an .xlsx or .csv file.');
      setParsedRows([]);
      return;
    }
    if (file.size === 0) {
      setFileError('The uploaded file is empty.');
      setParsedRows([]);
      return;
    }
    if (file.size > MAX_FILE_BYTES) {
      setFileError('File exceeds the 10 MB upload limit.');
      setParsedRows([]);
      return;
    }

    try {
      let workbook: XLSX.WorkBook;
      if (lowerName.endsWith('.csv')) {
        const text = (await file.text()).replace(/^\uFEFF/, '');
        workbook = XLSX.read(text, { type: 'string', raw: true });
      } else {
        const buffer = await file.arrayBuffer();
        workbook = XLSX.read(buffer, { type: 'array' });
      }

      const firstSheetName = workbook.SheetNames[0];
      if (!firstSheetName) {
        setFileError('No worksheet found in uploaded file.');
        setParsedRows([]);
        return;
      }
      const worksheet = workbook.Sheets[firstSheetName];
      const matrix = XLSX.utils.sheet_to_json<unknown[]>(worksheet, { header: 1, defval: '' });
      if (matrix.length < 2) {
        setFileError('File must contain a header row and at least one test row.');
        setParsedRows([]);
        return;
      }

      const rawHeaders = (matrix[0] || []).map((cell) => String(cell ?? '').trim()).filter(Boolean);
      const normalizedHeaders = rawHeaders.map(normalizeHeaderKey);
      if (!normalizedHeaders.includes('message')) {
        setFileError('Missing required column "message". Download the template to see expected columns.');
        setParsedRows([]);
        return;
      }

      const headerList = (matrix[0] || []).map((cell) => String(cell ?? '').trim());
      setInputHeaders(headerList.filter(Boolean));

      const nextRows: ParsedBulkRow[] = [];
      for (let i = 1; i < matrix.length; i += 1) {
        const rawArr = matrix[i] || [];
        const hasAnyValue = rawArr.some((v) => String(v ?? '').trim() !== '');
        if (!hasAnyValue) continue;

        const origCols: Record<string, string> = {};
        const normCols: Record<string, string> = {};
        headerList.forEach((hdr, colIdx) => {
          if (!hdr) return;
          const cellText = String(rawArr[colIdx] ?? '').trim();
          origCols[hdr] = cellText;
          normCols[normalizeHeaderKey(hdr)] = cellText;
        });

        const errors: string[] = [];
        const testId = normCols.test_id || '';
        if (!testId) errors.push('Missing test_id');

        const message = normCols.message || '';
        if (!message) errors.push('Missing message');

        const rawSpeaker = (normCols.speaker || 'agent').toLowerCase();
        let speaker: Speaker = 'agent';
        if (rawSpeaker !== 'agent' && rawSpeaker !== 'customer') {
          errors.push(`Invalid speaker "${normCols.speaker}"`);
        } else {
          speaker = rawSpeaker as Speaker;
        }

        const rawLang = (normCols.language || 'en').toLowerCase();
        const normLang = normalizeLanguageCode(rawLang);
        if (!rawLang || !ALLOWED_LANGUAGES.has(rawLang)) {
          errors.push(`Unsupported language "${normCols.language}"`);
        }

        const rawExpDec = (normCols.expected_decision || '').toUpperCase();
        let expDec: DecisionAction | '' = '';
        if (rawExpDec) {
          if (ALLOWED_DECISIONS.includes(rawExpDec as DecisionAction)) {
            expDec = rawExpDec as DecisionAction;
          } else {
            errors.push(`Invalid expected_decision "${normCols.expected_decision}"`);
          }
        }

        const rawExpLabel = (normCols.expected_label || '').toLowerCase();
        if (rawExpLabel && !ALLOWED_LABELS.has(rawExpLabel)) {
          errors.push(`Invalid expected_label "${normCols.expected_label}"`);
        }

        const rawAuth = (normCols.auth_state || 'VERIFIED').toUpperCase() as AuthState;
        let authState: AuthState = 'VERIFIED';
        if (!ALLOWED_AUTH_STATES.has(rawAuth)) {
          errors.push(`Invalid auth_state "${normCols.auth_state}"`);
        } else {
          authState = rawAuth;
        }

        nextRows.push({
          rowNumber: i + 1,
          originalColumns: origCols,
          test_id: testId || `ROW-${i + 1}`,
          category: normCols.category || 'general',
          language: normLang || 'en',
          speaker,
          message,
          expected_decision: expDec,
          expected_label: rawExpLabel,
          customer_context: normCols.customer_context || '',
          auth_state: authState,
          valid: errors.length === 0,
          validationErrors: errors,
        });
      }

      if (nextRows.length === 0) {
        setFileError('No populated data rows were found in the file.');
        setParsedRows([]);
        return;
      }

      setFileName(file.name);
      setParsedRows(nextRows);
      pushToast('File validated', `Loaded ${nextRows.length} rows (${nextRows.filter((r) => r.valid).length} valid).`, 'success');
    } catch (err) {
      setFileError(err instanceof Error ? `Could not read file: ${err.message}` : 'Failed to parse file.');
      setParsedRows([]);
    }
  };

  const handleRunAllTests = async () => {
    if (validRows.length === 0) return;
    cancelRunRef.current = false;
    setRunning(true);
    setCompletedCount(0);
    setResults([]);
    setExpandedRowKeys({});
    setExpandedTechKeys({});

    const batchId = `TEST_${Date.now()}`;
    const accumulated: BulkResultRecord[] = [];

    for (let idx = 0; idx < validRows.length; idx += 1) {
      if (cancelRunRef.current) break;
      const row = validRows[idx];
      try {
        const resp = await sentinelApi.evaluateBulkTestRow({
          test_id: row.test_id,
          category: row.category,
          language: row.language,
          speaker: row.speaker,
          message: row.message,
          customer_context: row.customer_context || null,
          auth_state: row.auth_state,
          calling_hour_local: callingHourLocal,
          batch_id: batchId,
        });

        const ev = resp.evaluation;
        const actualDecision = ev.intervention_action;
        const predictedLabel = ev.nlp_prediction?.predicted_label ?? null;
        const confidence = ev.nlp_prediction?.confidence ?? null;
        const triggeredPolicy = ev.triggered_policies.join(', ') || 'None';
        const latencyMs = ev.latency_breakdown.total_ms;

        const decisionMatch = row.expected_decision ? actualDecision === row.expected_decision : true;
        const classificationMismatch = Boolean(
          row.expected_label && row.speaker === 'agent' && predictedLabel !== row.expected_label
        );

        let status: BulkResultStatus = 'PASS';
        if (!decisionMatch) {
          status = 'DECISION_MISMATCH';
        } else if (classificationMismatch) {
          status = 'CLASSIFICATION_MISMATCH';
        }

        accumulated.push({
          row,
          response: resp,
          actual_decision: actualDecision,
          predicted_label: predictedLabel,
          confidence,
          triggered_policy: triggeredPolicy,
          decision_match: row.expected_decision ? decisionMatch : null,
          classification_mismatch: classificationMismatch,
          result_status: status,
          latency_ms: latencyMs,
          error_message: '',
        });
      } catch (err) {
        const msg =
          err instanceof ApiError
            ? `HTTP ${err.status}: ${err.message}`
            : err instanceof Error
            ? err.message
            : 'Request failed.';
        accumulated.push({
          row,
          response: null,
          actual_decision: null,
          predicted_label: null,
          confidence: null,
          triggered_policy: '—',
          decision_match: false,
          classification_mismatch: false,
          result_status: 'EVALUATION_ERROR',
          latency_ms: null,
          error_message: msg,
        });
      }

      setCompletedCount(idx + 1);
      setResults([...accumulated]);
    }

    setRunning(false);
    const passed = accumulated.filter(
      (r) => r.result_status === 'PASS' || r.result_status === 'CLASSIFICATION_MISMATCH'
    ).length;
    const errs = accumulated.filter((r) => r.result_status === 'EVALUATION_ERROR').length;
    pushToast(
      cancelRunRef.current ? 'Run stopped' : 'Test run complete',
      `Checked ${accumulated.length} rows: ${passed} passed, ${errs} errors.`,
      errs > 0 ? 'info' : 'success'
    );
  };

  const summaryStats = useMemo(() => {
    const total = validRows.length;
    const evaluated = results.filter((r) => r.result_status !== 'EVALUATION_ERROR').length;
    const errors = results.filter((r) => r.result_status === 'EVALUATION_ERROR').length;
    const passed = results.filter(
      (r) => r.result_status === 'PASS' || r.result_status === 'CLASSIFICATION_MISMATCH'
    ).length;
    const decisionMismatches = results.filter((r) => r.result_status === 'DECISION_MISMATCH').length;
    const classificationMismatches = results.filter((r) => r.classification_mismatch).length;
    return { total, evaluated, passed, decisionMismatches, classificationMismatches, errors };
  }, [validRows.length, results]);

  const availableLanguages = useMemo(
    () => Array.from(new Set(results.map((r) => r.row.language))).sort(),
    [results]
  );
  const availableCategories = useMemo(
    () => Array.from(new Set(results.map((r) => r.row.category))).sort(),
    [results]
  );

  const filteredResults = useMemo(() => {
    return results.filter((item) => {
      if (filterLanguage && item.row.language !== filterLanguage) return false;
      if (filterCategory && item.row.category !== filterCategory) return false;
      if (filterExpectedDecision && item.row.expected_decision !== filterExpectedDecision) return false;
      if (filterActualDecision && item.actual_decision !== filterActualDecision) return false;
      if (filterOutcome === 'PASSED') {
        if (item.result_status !== 'PASS' && item.result_status !== 'CLASSIFICATION_MISMATCH') return false;
      } else if (filterOutcome === 'FAILED') {
        if (item.result_status === 'PASS' || item.result_status === 'CLASSIFICATION_MISMATCH') return false;
      }
      return true;
    });
  }, [results, filterLanguage, filterCategory, filterExpectedDecision, filterActualDecision, filterOutcome]);

  const buildExportRows = () => {
    const origKeys = inputHeaders.length > 0 ? inputHeaders : TEMPLATE_COLUMNS;
    return results.map((res) => {
      const out: Record<string, string | number> = {};
      origKeys.forEach((col) => {
        const keyLower = normalizeHeaderKey(col);
        if (keyLower === 'message' && res.response?.evaluation.candidate_text) {
          out[col] = res.response.evaluation.candidate_text;
        } else if (keyLower === 'customer_context' && res.response?.customer_context_applied) {
          out[col] = res.response.redacted_customer_context ?? '';
        } else {
          out[col] = res.row.originalColumns[col] ?? '';
        }
      });
      out.record_type = 'TEST';
      out.actual_decision = res.actual_decision ?? 'ERROR';
      out.predicted_label = res.predicted_label ?? '';
      out.confidence = res.confidence !== null ? Number(res.confidence.toFixed(4)) : '';
      out.triggered_policy = res.triggered_policy;
      out.result_status =
        res.result_status === 'PASS'
          ? 'PASSED'
          : res.result_status === 'CLASSIFICATION_MISMATCH'
          ? 'PASSED_WITH_CLASSIFICATION_MISMATCH'
          : res.result_status;
      out.latency_ms = res.latency_ms !== null ? Number(res.latency_ms.toFixed(2)) : '';
      out.error_message = res.error_message;
      return out;
    });
  };

  const handleExportXlsx = () => {
    if (results.length === 0) return;
    const exportData = buildExportRows();
    const ws = XLSX.utils.json_to_sheet(exportData);
    const wb = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(wb, ws, 'SENTINEL_Results');
    XLSX.writeFile(wb, `sentinel_bulk_results_${Date.now()}.xlsx`);
    pushToast('Exported XLSX', `Downloaded ${exportData.length} TEST records.`, 'success');
  };

  const handleExportCsv = () => {
    if (results.length === 0) return;
    const exportData = buildExportRows();
    const cols = Object.keys(exportData[0]);
    const lines = [
      cols.map(csvEscapeCell).join(','),
      ...exportData.map((row) => cols.map((c) => csvEscapeCell(String(row[c] ?? ''))).join(',')),
    ];
    const blob = new Blob([`\uFEFF${lines.join('\r\n')}`], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `sentinel_bulk_results_${Date.now()}.csv`;
    link.click();
    URL.revokeObjectURL(url);
    pushToast('Exported CSV', `Downloaded UTF-8 CSV (${exportData.length} rows).`, 'success');
  };

  const progressPct = validRows.length > 0 ? Math.round((completedCount / validRows.length) * 100) : 0;

  return (
    <div className="space-y-5">
      {/* Header & Stage Stepper */}
      <div className="rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] px-5 py-4 flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-semibold text-[#0F172A]">Upload Test File</h2>
            <span className="rounded border border-[#C7D7FE] bg-[#EFF4FF] px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-[#1E3A8A]">
              Test Mode
            </span>
          </div>
          <p className="mt-0.5 text-xs text-[#64748B]">
            Upload Excel (.xlsx) or CSV test cases across English, Hindi, Hinglish, and Tamil without affecting operational data.
          </p>
        </div>

        <div className="flex items-center gap-2 text-xs">
          {[
            { num: 1, label: '1. Upload' },
            { num: 2, label: '2. Preview & Run' },
            { num: 3, label: '3. Results & Export' },
          ].map((step) => {
            const active = currentStage === step.num;
            const done = currentStage > step.num;
            return (
              <span
                key={step.num}
                className={`rounded-md border px-2.5 py-1 font-medium ${
                  active
                    ? 'border-[#1E3A8A] bg-[#EFF4FF] text-[#1E3A8A]'
                    : done
                    ? 'border-[#BBF7D0] bg-[#F0FDF4] text-[#166534]'
                    : 'border-[#E4E2DD] bg-[#F9F8F6] text-[#64748B]'
                }`}
              >
                {step.label}
              </span>
            );
          })}
        </div>
      </div>

      {/* Stage 1: Upload File */}
      <div className="rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-[#0F172A]">Stage 1 — Upload File</h3>
            <p className="text-xs text-[#64748B]">
              Columns: <span className="font-mono text-[11px]">test_id, category, language, speaker, message, expected_decision, expected_label, customer_context</span>
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleDownloadTemplate}
              className="inline-flex items-center gap-1.5 rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-3 py-1.5 text-xs font-medium text-[#0F172A] hover:bg-[#EFF4FF]"
            >
              <Download className="h-3.5 w-3.5 text-[#1E3A8A]" />
              Download Excel Template (.xlsx)
            </button>
            {parsedRows.length > 0 && (
              <button
                type="button"
                onClick={resetAll}
                className="inline-flex items-center gap-1.5 rounded-md border border-[#E4E2DD] bg-[#FFFFFF] px-3 py-1.5 text-xs font-medium text-[#64748B] hover:text-[#0F172A]"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                Reset
              </button>
            )}
          </div>
        </div>

        <label className="flex flex-col items-center justify-center rounded-lg border border-dashed border-[#CBD5E1] bg-[#F9F8F6]/70 px-6 py-7 text-center cursor-pointer hover:bg-[#EFF4FF]/40 transition-colors">
          <Upload className="h-5 w-5 text-[#1E3A8A]" />
          <span className="mt-2 text-xs font-medium text-[#0F172A]">
            {fileName ? `Selected: ${fileName}` : 'Choose an Excel (.xlsx) or CSV (.csv) file'}
          </span>
          <span className="mt-1 text-[11px] text-[#64748B]">
            Supports English, Hindi (Devanagari), Hinglish, and Tamil script · Max 10 MB
          </span>
          <input
            ref={fileInputRef}
            type="file"
            accept=".xlsx,.csv"
            className="hidden"
            onChange={(e) => handleFileUpload(e.target.files?.[0])}
          />
        </label>

        {fileError && (
          <div className="flex items-center gap-2 rounded-md border border-[#FECACA] bg-[#FEF2F2] px-4 py-2.5 text-xs text-[#991B1B]">
            <XCircle className="h-4 w-4 shrink-0" />
            <span>{fileError}</span>
          </div>
        )}
      </div>

      {/* Stage 2: Preview & Run */}
      {parsedRows.length > 0 && (
        <div className="rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] overflow-hidden">
          <div className="border-b border-[#E4E2DD] px-5 py-4 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-semibold text-[#0F172A]">Stage 2 — Preview &amp; Run</h3>
              <p className="mt-0.5 text-xs text-[#64748B] tabular-nums">
                {parsedRows.length} rows parsed ·{' '}
                <span className="font-medium text-[#166534]">{validRows.length} valid</span>
                {invalidRows.length > 0 && (
                  <>
                    {' '}
                    · <span className="font-medium text-[#991B1B]">{invalidRows.length} invalid</span>
                  </>
                )}
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <div className="flex items-center gap-1.5 text-xs">
                <label className="text-[11px] text-[#64748B]">Calling Hour:</label>
                <input
                  type="number"
                  min={0}
                  max={23}
                  disabled={running}
                  value={callingHourLocal}
                  onChange={(e) => setCallingHourLocal(Math.min(23, Math.max(0, Number(e.target.value) || 0)))}
                  className="w-16 rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-2 py-1 text-xs text-[#0F172A] tabular-nums"
                />
              </div>

              {running ? (
                <button
                  type="button"
                  onClick={() => {
                    cancelRunRef.current = true;
                  }}
                  className="inline-flex items-center gap-1.5 rounded-md border border-[#FECACA] bg-[#FEF2F2] px-4 py-2 text-xs font-medium text-[#991B1B]"
                >
                  <Square className="h-3.5 w-3.5" />
                  Stop ({completedCount}/{validRows.length})
                </button>
              ) : (
                <button
                  type="button"
                  disabled={validRows.length === 0}
                  onClick={handleRunAllTests}
                  className="inline-flex items-center gap-1.5 rounded-md bg-[#1E3A8A] px-4 py-2 text-xs font-medium text-white hover:bg-[#172554] disabled:opacity-50"
                >
                  <Play className="h-3.5 w-3.5" />
                  Run All Tests ({validRows.length})
                </button>
              )}
            </div>
          </div>

          {(running || completedCount > 0) && (
            <div className="border-b border-[#E4E2DD] bg-[#F9F8F6]/70 px-5 py-3 space-y-1.5">
              <div className="flex items-center justify-between text-xs">
                <span className="font-medium text-[#0F172A]">
                  {running ? 'Running isolated policy checks...' : 'Batch execution complete'}
                </span>
                <span className="font-mono text-[#475569] tabular-nums">
                  {completedCount} / {validRows.length} ({progressPct}%)
                </span>
              </div>
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#E4E2DD]">
                <div
                  className="h-full rounded-full bg-[#1E3A8A] transition-all duration-200"
                  style={{ width: `${progressPct}%` }}
                />
              </div>
            </div>
          )}

          <div className="overflow-x-auto max-h-[300px]">
            <table className="w-full text-left text-xs">
              <thead className="sticky top-0 bg-[#F9F8F6] text-[11px] font-medium uppercase tracking-wider text-[#64748B]">
                <tr>
                  <th className="px-4 py-2.5">Validation</th>
                  <th className="px-4 py-2.5">Test ID</th>
                  <th className="px-4 py-2.5">Lang</th>
                  <th className="px-4 py-2.5">Speaker</th>
                  <th className="px-4 py-2.5">Category</th>
                  <th className="px-4 py-2.5">Message</th>
                  <th className="px-4 py-2.5">Expected</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#EFECE7]">
                {parsedRows.map((row) => (
                  <tr key={`${row.rowNumber}-${row.test_id}`} className={row.valid ? 'hover:bg-[#F9F8F6]/60' : 'bg-[#FEF2F2]/40'}>
                    <td className="px-4 py-2.5 whitespace-nowrap">
                      {row.valid ? (
                        <span className="inline-flex items-center gap-1 text-[11px] font-medium text-[#166534]">
                          <CheckCircle2 className="h-3.5 w-3.5" /> Ready
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 text-[11px] font-medium text-[#991B1B]" title={row.validationErrors.join('; ')}>
                          <AlertTriangle className="h-3.5 w-3.5" /> {row.validationErrors[0]}
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-2.5 font-mono text-[11px] text-[#0F172A]">{row.test_id}</td>
                    <td className="px-4 py-2.5 uppercase text-[#64748B]">{row.language}</td>
                    <td className="px-4 py-2.5 text-[#0F172A]">{row.speaker === 'customer' ? 'Customer' : 'Agent'}</td>
                    <td className="px-4 py-2.5 text-[#475569]">{formatCategoryLabel(row.category)}</td>
                    <td className="px-4 py-2.5 max-w-md truncate text-[#0F172A]" title={row.message}>
                      {row.message}
                      {row.customer_context && (
                        <span className="ml-2 rounded border border-[#C7D7FE] bg-[#EFF4FF] px-1.5 py-0.5 text-[10px] text-[#1E3A8A]">
                          +Context
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-2.5 whitespace-nowrap">
                      {row.expected_decision ? <DecisionBadge action={row.expected_decision} compact /> : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Stage 3: Results & Export */}
      {results.length > 0 && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
            {[
              { label: 'Total Test Cases', value: summaryStats.total, tone: 'text-[#0F172A]' },
              { label: 'Successfully Checked', value: summaryStats.evaluated, tone: 'text-[#0F172A]' },
              { label: 'Passed (Decision Match)', value: summaryStats.passed, tone: 'text-[#166534]' },
              { label: 'Decision Mismatches', value: summaryStats.decisionMismatches, tone: 'text-[#991B1B]' },
              { label: 'Classification Mismatches', value: summaryStats.classificationMismatches, tone: 'text-[#92400E]' },
              { label: 'Evaluation Errors', value: summaryStats.errors, tone: 'text-[#9A3412]' },
            ].map((card) => (
              <div key={card.label} className="rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] p-4">
                <p className="text-[11px] font-medium text-[#64748B]">{card.label}</p>
                <p className={`mt-1.5 text-xl font-semibold tabular-nums ${card.tone}`}>{card.value}</p>
              </div>
            ))}
          </div>

          <div className="rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] overflow-hidden">
            <div className="border-b border-[#E4E2DD] px-5 py-4 flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-semibold text-[#0F172A]">Stage 3 — Results ({filteredResults.length})</h3>
                <p className="text-xs text-[#64748B]">
                  Click any row to inspect decision details and technical metrics. All rows are isolated and marked TEST.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={handleExportXlsx}
                  className="inline-flex items-center gap-1.5 rounded-md border border-[#BBF7D0] bg-[#F0FDF4] px-3 py-1.5 text-xs font-medium text-[#166534] hover:bg-[#DCFCE7]"
                >
                  <FileSpreadsheet className="h-3.5 w-3.5" />
                  Export XLSX
                </button>
                <button
                  type="button"
                  onClick={handleExportCsv}
                  className="inline-flex items-center gap-1.5 rounded-md border border-[#E4E2DD] bg-[#F9F8F6] px-3 py-1.5 text-xs font-medium text-[#0F172A] hover:bg-[#EFF4FF]"
                >
                  <Download className="h-3.5 w-3.5 text-[#1E3A8A]" />
                  Export CSV
                </button>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3 border-b border-[#E4E2DD] bg-[#F9F8F6]/70 px-5 py-3 sm:grid-cols-5 text-xs">
              <select value={filterLanguage} onChange={(e) => setFilterLanguage(e.target.value)} className="rounded-md border border-[#E4E2DD] bg-[#FFFFFF] px-2.5 py-1.5 text-[#0F172A]">
                <option value="">All Languages</option>
                {availableLanguages.map((lang) => (
                  <option key={lang} value={lang}>
                    {lang.toUpperCase()}
                  </option>
                ))}
              </select>

              <select value={filterCategory} onChange={(e) => setFilterCategory(e.target.value)} className="rounded-md border border-[#E4E2DD] bg-[#FFFFFF] px-2.5 py-1.5 text-[#0F172A]">
                <option value="">All Categories</option>
                {availableCategories.map((cat) => (
                  <option key={cat} value={cat}>
                    {formatCategoryLabel(cat)}
                  </option>
                ))}
              </select>

              <select value={filterExpectedDecision} onChange={(e) => setFilterExpectedDecision(e.target.value)} className="rounded-md border border-[#E4E2DD] bg-[#FFFFFF] px-2.5 py-1.5 text-[#0F172A]">
                <option value="">All Expected Decisions</option>
                {ALLOWED_DECISIONS.map((d) => (
                  <option key={d} value={d}>
                    Expected: {d}
                  </option>
                ))}
              </select>

              <select value={filterActualDecision} onChange={(e) => setFilterActualDecision(e.target.value)} className="rounded-md border border-[#E4E2DD] bg-[#FFFFFF] px-2.5 py-1.5 text-[#0F172A]">
                <option value="">All Actual Decisions</option>
                {ALLOWED_DECISIONS.map((d) => (
                  <option key={d} value={d}>
                    Actual: {d}
                  </option>
                ))}
              </select>

              <select value={filterOutcome} onChange={(e) => setFilterOutcome(e.target.value as 'ALL' | 'PASSED' | 'FAILED')} className="rounded-md border border-[#E4E2DD] bg-[#FFFFFF] px-2.5 py-1.5 text-[#0F172A]">
                <option value="ALL">All Outcomes</option>
                <option value="PASSED">Passed Only</option>
                <option value="FAILED">Failed / Errors Only</option>
              </select>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-[#F9F8F6] text-[11px] font-medium uppercase tracking-wider text-[#64748B]">
                  <tr>
                    <th className="px-4 py-2.5">Test ID</th>
                    <th className="px-4 py-2.5">Lang / Role</th>
                    <th className="px-4 py-2.5">Expected vs Actual</th>
                    <th className="px-4 py-2.5">Policy Triggered</th>
                    <th className="px-4 py-2.5">Status</th>
                    <th className="px-4 py-2.5 text-right">Time</th>
                    <th className="px-4 py-2.5" />
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#EFECE7]">
                  {filteredResults.map((res) => {
                    const rowKey = `${res.row.rowNumber}-${res.row.test_id}`;
                    const isExpanded = !!expandedRowKeys[rowKey];
                    const techOpen = !!expandedTechKeys[rowKey];
                    const badge = STATUS_BADGE_MAP[res.result_status];
                    const ev = res.response?.evaluation;

                    return (
                      <React.Fragment key={rowKey}>
                        <tr
                          onClick={() => setExpandedRowKeys((prev) => ({ ...prev, [rowKey]: !prev[rowKey] }))}
                          className="cursor-pointer hover:bg-[#F9F8F6]/80"
                        >
                          <td className="px-4 py-3 whitespace-nowrap">
                            <div className="flex items-center gap-1.5">
                              <span className="rounded border border-[#C7D7FE] bg-[#EFF4FF] px-1.5 py-0.5 text-[10px] font-semibold text-[#1E3A8A]">
                                TEST
                              </span>
                              <span className="font-mono text-[11px] font-medium text-[#0F172A]">{res.row.test_id}</span>
                            </div>
                          </td>
                          <td className="px-4 py-3 whitespace-nowrap text-[#475569]">
                            <span className="uppercase">{res.row.language}</span> ·{' '}
                            {res.row.speaker === 'customer' ? 'Customer' : 'Agent'}
                          </td>
                          <td className="px-4 py-3 whitespace-nowrap">
                            <div className="flex items-center gap-1.5">
                              {res.row.expected_decision ? (
                                <DecisionBadge action={res.row.expected_decision} compact />
                              ) : (
                                <span className="text-[#64748B]">—</span>
                              )}
                              <span className="text-[#64748B]">→</span>
                              {res.actual_decision ? (
                                <DecisionBadge action={res.actual_decision} compact />
                              ) : (
                                <span className="text-[#9A3412] font-medium">ERROR</span>
                              )}
                            </div>
                          </td>
                          <td className="px-4 py-3 text-[#475569]">
                            {ev?.triggered_rules.length
                              ? formatCategoryLabel(ev.triggered_rules[0].category)
                              : res.predicted_label
                              ? formatCategoryLabel(res.predicted_label)
                              : 'None'}
                          </td>
                          <td className="px-4 py-3 whitespace-nowrap">
                            <span className={`inline-block rounded border px-2 py-0.5 text-[11px] font-medium ${badge.cls}`}>
                              {badge.label}
                            </span>
                          </td>
                          <td className="px-4 py-3 text-right font-mono text-[11px] text-[#475569] whitespace-nowrap tabular-nums">
                            {res.latency_ms !== null ? `${res.latency_ms.toFixed(1)} ms` : '—'}
                          </td>
                          <td className="px-4 py-3 text-right text-[#64748B]">
                            {isExpanded ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
                          </td>
                        </tr>

                        {/* Level 2: Expanded Decision Details */}
                        {isExpanded && (
                          <tr className="bg-[#F9F8F6]/70">
                            <td colSpan={7} className="px-5 py-4">
                              <div className="rounded-md border border-[#E4E2DD] bg-white p-4 space-y-3 text-xs">
                                {res.error_message ? (
                                  <div className="text-[#991B1B] font-medium">Error: {res.error_message}</div>
                                ) : (
                                  <>
                                    <p className="text-[13px] text-[#0F172A]">
                                      {explainInterventionPlain(
                                        res.actual_decision,
                                        ev?.triggered_rules[0]?.category || res.predicted_label
                                      )}
                                    </p>

                                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                                      {res.row.customer_context && (
                                        <div className="rounded-md border border-[#DBEAFE] bg-[#F8FAFF] p-2.5">
                                          <p className="text-[10px] font-semibold uppercase text-[#1E3A8A]">
                                            Customer Context (PII-Redacted)
                                          </p>
                                          <p className="mt-1 text-[#0F172A]">
                                            {res.response?.redacted_customer_context || res.row.customer_context}
                                          </p>
                                        </div>
                                      )}
                                      <div className="rounded-md border border-[#EFECE7] bg-[#F9F8F6] p-2.5">
                                        <p className="text-[10px] font-semibold uppercase text-[#64748B]">
                                          Checked Message (PII-Redacted)
                                        </p>
                                        <p className="mt-1 text-[#0F172A]">{ev?.candidate_text || res.row.message}</p>
                                      </div>
                                    </div>

                                    {ev && (
                                      <div className="text-[11px] text-[#475569]">
                                        <span className="font-medium text-[#0F172A]">Decision explanation: </span>
                                        {ev.decision_reason}
                                      </div>
                                    )}

                                    {/* Level 3: Technical Details */}
                                    <div className="border-t border-[#EFECE7] pt-2.5">
                                      <button
                                        type="button"
                                        onClick={(e) => {
                                          e.stopPropagation();
                                          setExpandedTechKeys((prev) => ({ ...prev, [rowKey]: !prev[rowKey] }));
                                        }}
                                        className="inline-flex items-center gap-1 text-[11px] font-medium text-[#64748B] hover:text-[#0F172A]"
                                      >
                                        {techOpen ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                                        {techOpen ? 'Hide technical details' : 'Technical details'}
                                      </button>

                                      {techOpen && ev && (
                                        <div className="mt-2.5 rounded-md bg-[#F9F8F6] p-3 space-y-2 text-[11px] text-[#475569]">
                                          <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                                            <div>
                                              Classification:{' '}
                                              <span className="font-mono text-[#0F172A]">
                                                {res.predicted_label || 'none'}
                                              </span>
                                            </div>
                                            <div>
                                              Confidence:{' '}
                                              <span className="font-mono text-[#0F172A] tabular-nums">
                                                {res.confidence !== null ? `${(res.confidence * 100).toFixed(1)}%` : '—'}
                                              </span>
                                            </div>
                                            <div>
                                              Policy IDs:{' '}
                                              <span className="font-mono text-[#0F172A]">{res.triggered_policy}</span>
                                            </div>
                                            <div>
                                              Test Call ID:{' '}
                                              <span className="font-mono text-[#0F172A]">{res.response?.test_call_id}</span>
                                            </div>
                                            <div>
                                              Customer Ref:{' '}
                                              <span className="font-mono text-[#0F172A]">{res.response?.test_customer_ref}</span>
                                            </div>
                                            <div>
                                              Versions:{' '}
                                              <span className="font-mono text-[#0F172A]">
                                                {ev.model_version} · {ev.policy_version}
                                              </span>
                                            </div>
                                          </div>
                                          {ev.nlp_prediction?.probabilities && (
                                            <div className="flex flex-wrap gap-1.5 pt-1">
                                              {Object.entries(ev.nlp_prediction.probabilities).map(([lbl, p]) => (
                                                <span
                                                  key={lbl}
                                                  className="rounded border border-[#E4E2DD] bg-[#FFFFFF] px-1.5 py-0.5 font-mono text-[10px]"
                                                >
                                                  {lbl}: {(p * 100).toFixed(1)}%
                                                </span>
                                              ))}
                                            </div>
                                          )}
                                        </div>
                                      )}
                                    </div>
                                  </>
                                )}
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
        </div>
      )}
    </div>
  );
};
