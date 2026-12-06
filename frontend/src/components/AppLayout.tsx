import React, { useEffect, useState } from 'react';
import { NavLink, useLocation } from 'react-router-dom';
import {
  BarChart3,
  ChevronRight,
  FlaskConical,
  LayoutDashboard,
  Menu,
  MessageSquareText,
  Settings,
  ShieldCheck,
  X,
} from 'lucide-react';
import { sentinelApi } from '../api/client';
import type { ReadinessResponse } from '../types/sentinel';
import { BrandMark } from './BrandMark';

interface NavItem {
  to: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}

const NAV_ITEMS: NavItem[] = [
  { to: '/', label: 'Overview', icon: LayoutDashboard },
  { to: '/conversations', label: 'Conversations', icon: MessageSquareText },
  { to: '/compliance', label: 'Compliance Centre', icon: ShieldCheck },
  { to: '/insights', label: 'Insights & Audit', icon: BarChart3 },
  { to: '/testing', label: 'Safety Tests', icon: FlaskConical },
  { to: '/settings', label: 'Settings', icon: Settings },
];

export const AppLayout: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const location = useLocation();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [status, setStatus] = useState<'ready' | 'degraded' | 'offline'>('offline');

  useEffect(() => {
    let active = true;
    const probe = async () => {
      try {
        const { data }: { data: ReadinessResponse } = await sentinelApi.getReady();
        if (!active) return;
        setStatus(data.status === 'ready' ? 'ready' : 'degraded');
      } catch {
        if (!active) return;
        setStatus('offline');
      }
    };
    probe();
    const timer = window.setInterval(probe, 30000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [location.pathname]);

  const currentNav =
    NAV_ITEMS.find((item) => (item.to === '/' ? location.pathname === '/' : location.pathname.startsWith(item.to))) ||
    NAV_ITEMS[0];

  const statusPill =
    status === 'ready'
      ? { dot: 'bg-[#16A34A]', text: 'text-[#166534]', bg: 'bg-[#F0FDF4] border-[#BBF7D0]', label: 'Operational' }
      : status === 'degraded'
      ? { dot: 'bg-[#D97706]', text: 'text-[#92400E]', bg: 'bg-[#FFFBEB] border-[#FDE68A]', label: 'Attention needed' }
      : { dot: 'bg-[#DC2626]', text: 'text-[#991B1B]', bg: 'bg-[#FEF2F2] border-[#FECACA]', label: 'Offline' };

  const SidebarContent = (
    <div className="flex h-full flex-col justify-between bg-[#FFFFFF] border-r border-[#E4E2DD]">
      <div>
        <div className="flex h-14 items-center justify-between border-b border-[#E4E2DD] px-5">
          <BrandMark />
          <button
            type="button"
            onClick={() => setMobileOpen(false)}
            className="lg:hidden rounded-md p-1 text-[#64748B] hover:bg-[#F9F8F6]"
            aria-label="Close navigation"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="px-4 pt-5 pb-1.5">
          <p className="text-[11px] font-medium uppercase tracking-wider text-[#64748B]">
            Workspace
          </p>
        </div>

        <nav className="space-y-0.5 px-3">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.to === '/'}
                onClick={() => setMobileOpen(false)}
                className={({ isActive }) =>
                  `group flex items-center gap-2.5 rounded-md px-3 py-2 text-[13px] font-medium transition-colors ${
                    isActive
                      ? 'bg-[#EFF4FF] text-[#1E3A8A] border border-[#C7D7FE]'
                      : 'text-[#475569] hover:bg-[#F9F8F6] hover:text-[#0F172A] border border-transparent'
                  }`
                }
              >
                {({ isActive }) => (
                  <>
                    <Icon
                      className={`h-4 w-4 shrink-0 ${
                        isActive ? 'text-[#1E3A8A]' : 'text-[#64748B] group-hover:text-[#0F172A]'
                      }`}
                    />
                    <span className="truncate">{item.label}</span>
                  </>
                )}
              </NavLink>
            );
          })}
        </nav>
      </div>

      <div className="border-t border-[#E4E2DD] px-5 py-3.5">
        <p className="text-[11px] font-medium text-[#475569]">SENTINEL Collections</p>
        <p className="mt-0.5 text-[11px] text-[#64748B]">
          Independent compliance project · Yubi Challenge
        </p>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen bg-[#F9F8F6] text-[#0F172A] flex">
      <aside className="hidden lg:block w-56 shrink-0 sticky top-0 h-screen">{SidebarContent}</aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-40 flex lg:hidden">
          <div className="fixed inset-0 bg-[#0F172A]/35" onClick={() => setMobileOpen(false)} />
          <div className="relative z-50 w-56 h-full">{SidebarContent}</div>
        </div>
      )}

      <div className="flex-1 min-w-0 flex flex-col">
        <header className="sticky top-0 z-20 flex h-14 items-center justify-between border-b border-[#E4E2DD] bg-[#FFFFFF]/95 px-4 sm:px-6 lg:px-8 backdrop-blur-sm">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="lg:hidden rounded-md border border-[#E4E2DD] p-1.5 text-[#0F172A] hover:bg-[#F9F8F6]"
              aria-label="Open navigation"
            >
              <Menu className="h-4 w-4" />
            </button>
            <div className="flex items-center gap-2 min-w-0">
              <span className="hidden sm:inline text-xs font-medium text-[#64748B]">SENTINEL</span>
              <ChevronRight className="hidden sm:inline h-3.5 w-3.5 text-[#CBD5E1]" />
              <h1 className="text-sm sm:text-[15px] font-semibold tracking-tight text-[#0F172A] truncate">
                {currentNav.label}
              </h1>
            </div>
          </div>

          <NavLink
            to="/settings"
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition-colors ${statusPill.bg} ${statusPill.text}`}
          >
            <span className={`h-1.5 w-1.5 rounded-full ${statusPill.dot}`} />
            {statusPill.label}
          </NavLink>
        </header>

        <main className="flex-1 px-4 py-6 sm:px-6 lg:px-8 max-w-[1360px] w-full mx-auto">
          {children}
        </main>
      </div>
    </div>
  );
};
