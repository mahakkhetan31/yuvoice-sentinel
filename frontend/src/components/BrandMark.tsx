import React from 'react';

interface BrandMarkProps {
  compact?: boolean;
}

export const BrandMark: React.FC<BrandMarkProps> = ({ compact = false }) => {
  return (
    <div className="flex items-center gap-2.5 select-none">
      <svg
        width="30"
        height="30"
        viewBox="0 0 32 32"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        aria-label="SENTINEL mark"
        className="shrink-0"
      >
        <rect x="1" y="1" width="30" height="30" rx="7" fill="#0F172A" />
        <path
          d="M16 6.8L23 9.7V15.3C23 19.9 19.95 23.85 16 25.15C12.05 23.85 9 19.9 9 15.3V9.7L16 6.8Z"
          stroke="#E2E8F0"
          strokeWidth="1.6"
          strokeLinejoin="round"
        />
        <path
          d="M12.9 16.0L15.0 18.1L19.3 13.6"
          stroke="#93C5FD"
          strokeWidth="1.9"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
      {!compact && (
        <div className="leading-tight">
          <div className="text-[14px] font-semibold tracking-tight text-[#0F172A]">SENTINEL</div>
          <div className="text-[11px] font-normal text-[#64748B]">Compliance Operations</div>
        </div>
      )}
    </div>
  );
};
