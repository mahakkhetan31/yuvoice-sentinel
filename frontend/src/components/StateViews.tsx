import React from 'react';
import { AlertCircle, Inbox, KeyRound, Loader2, RefreshCw } from 'lucide-react';
import { Link } from 'react-router-dom';

export const LoadingState: React.FC<{ label?: string }> = ({ label = 'Loading records...' }) => (
  <div className="flex flex-col items-center justify-center rounded-lg border border-[#E4E2DD] bg-[#FFFFFF] px-6 py-12 text-center">
    <Loader2 className="h-5 w-5 animate-spin text-[#1E3A8A]" />
    <p className="mt-3 text-sm text-[#64748B]">{label}</p>
  </div>
);

export const EmptyState: React.FC<{
  title: string;
  description: string;
  action?: React.ReactNode;
}> = ({ title, description, action }) => (
  <div className="flex flex-col items-center justify-center rounded-lg border border-dashed border-[#D6D3CD] bg-[#FFFFFF] px-6 py-12 text-center">
    <div className="flex h-9 w-9 items-center justify-center rounded-md border border-[#E4E2DD] bg-[#F9F8F6] text-[#475569]">
      <Inbox className="h-4 w-4" />
    </div>
    <h3 className="mt-3 text-sm font-medium text-[#0F172A]">{title}</h3>
    <p className="mt-1 max-w-md text-xs leading-relaxed text-[#64748B]">{description}</p>
    {action && <div className="mt-4">{action}</div>}
  </div>
);

export const ErrorBanner: React.FC<{
  message: string;
  statusCode?: number;
  onRetry?: () => void;
}> = ({ message, statusCode, onRetry }) => {
  const isAuth = statusCode === 401;
  return (
    <div
      className={`flex flex-wrap items-center justify-between gap-3 rounded-lg border px-4 py-3 ${
        isAuth ? 'border-[#C7D2FE] bg-[#EEF2FF]' : 'border-[#FECACA] bg-[#FEF2F2]'
      }`}
    >
      <div className="flex items-start gap-2.5">
        {isAuth ? (
          <KeyRound className="mt-0.5 h-4 w-4 shrink-0 text-[#3730A3]" />
        ) : (
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-[#991B1B]" />
        )}
        <div>
          <p className={`text-sm font-medium ${isAuth ? 'text-[#3730A3]' : 'text-[#991B1B]'}`}>
            {isAuth ? 'API access key required' : 'Unable to reach service'}
          </p>
          <p className="mt-0.5 text-xs text-[#475569]">{message}</p>
        </div>
      </div>
      <div className="flex items-center gap-2">
        {isAuth && (
          <Link
            to="/settings"
            className="rounded-md border border-[#C7D2FE] bg-white px-3 py-1.5 text-xs font-medium text-[#3730A3] hover:bg-[#F9F8F6]"
          >
            Open Settings
          </Link>
        )}
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#E4E2DD] bg-white px-3 py-1.5 text-xs font-medium text-[#0F172A] hover:bg-[#F9F8F6]"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Retry
          </button>
        )}
      </div>
    </div>
  );
};
