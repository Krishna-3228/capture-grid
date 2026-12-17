import { Navigate, Route, Routes } from "react-router-dom";

import { ProtectedRoute } from "@/components/ProtectedRoute";
import { useAuthSession } from "@/hooks/useAuth";
import { AppShell } from "@/layouts/AppShell";
import { DashboardPage } from "@/pages/DashboardPage";
import { LoginPage } from "@/pages/LoginPage";
import { PlaceholderPage } from "@/pages/PlaceholderPage";

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />

      <Route element={<ProtectedRoute />}>
        <Route element={<AppShell />}>
          <Route path="/" element={<DashboardPage />} />
          <Route
            path="/discovery"
            element={
              <PlaceholderPage
                title="Business Discovery"
                phase="Phase 2"
                description="Google Places API search, CSV lead import, and permitted website extraction."
              />
            }
          />
          <Route
            path="/leads"
            element={
              <PlaceholderPage
                title="Leads"
                phase="Phase 2"
                description="Lead directory, duplicate review, email validation, and AI classification."
              />
            }
          />
          <Route
            path="/leads/:id"
            element={
              <PlaceholderPage
                title="Lead Details"
                phase="Phase 2"
                description="Company profile, contacts, source provenance, and outreach history."
              />
            }
          />
          <Route
            path="/campaigns"
            element={
              <PlaceholderPage
                title="Campaigns"
                phase="Phase 4"
                description="Manual recipient review, PDF attachments, and Gmail outreach tracking."
              />
            }
          />
          <Route
            path="/campaigns/:id"
            element={
              <PlaceholderPage
                title="Campaign Details"
                phase="Phase 4"
                description="Recipient approval queue, send progress, and delivery reconciliation."
              />
            }
          />
          <Route
            path="/templates"
            element={
              <PlaceholderPage
                title="Email Templates"
                phase="Phase 4"
                description="Outreach email templates with dynamic placeholders and live preview."
              />
            }
          />
          <Route
            path="/integrations"
            element={
              <PlaceholderPage
                title="Integrations"
                phase="Phase 4"
                description="Gmail OAuth 2.0 connection health and external API readiness."
              />
            }
          />
          <Route
            path="/settings"
            element={
              <PlaceholderPage
                title="Settings"
                phase="Phase 6"
                description="Exporter defaults and campaign sending guardrails."
              />
            }
          />
        </Route>
      </Route>

      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

export default function App() {
  useAuthSession();
  return <AppRoutes />;
}
