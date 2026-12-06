import React from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { AppLayout } from './components/AppLayout';
import { ToastProvider } from './components/ToastContext';
import { ComplianceCentrePage } from './pages/ComplianceCentrePage';
import { ConversationsPage } from './pages/ConversationsPage';
import { InsightsAuditPage } from './pages/InsightsAuditPage';
import { OverviewPage } from './pages/OverviewPage';
import { SafetyTestingPage } from './pages/SafetyTestingPage';
import { SettingsPage } from './pages/SettingsPage';

export const App: React.FC = () => {
  return (
    <ToastProvider>
      <BrowserRouter>
        <AppLayout>
          <Routes>
            <Route path="/" element={<OverviewPage />} />
            <Route path="/conversations" element={<ConversationsPage />} />
            <Route path="/compliance" element={<ComplianceCentrePage />} />
            <Route path="/insights" element={<InsightsAuditPage />} />
            <Route path="/testing" element={<SafetyTestingPage />} />
            <Route path="/settings" element={<SettingsPage />} />

            {/* Clean backwards-compatible route redirects */}
            <Route path="/monitoring" element={<Navigate to="/conversations" replace />} />
            <Route path="/policies" element={<Navigate to="/compliance" replace />} />
            <Route path="/analytics" element={<Navigate to="/insights?tab=analytics" replace />} />
            <Route path="/audit" element={<Navigate to="/insights?tab=audit" replace />} />
            <Route path="/adversarial" element={<Navigate to="/testing" replace />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </AppLayout>
      </BrowserRouter>
    </ToastProvider>
  );
};

export default App;
