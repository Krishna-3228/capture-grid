import {
  Activity,
  Building2,
  FileText,
  Globe,
  LayoutDashboard,
  LogOut,
  Mail,
  Plug,
  Settings,
} from "lucide-react";
import { NavLink, Outlet } from "react-router-dom";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useAuthActions } from "@/hooks/useAuth";
import { useJobs } from "@/hooks/useJobs";
import { cn } from "@/lib/utils";
import { useAuthStore } from "@/stores/authStore";

const NAV_ITEMS = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/discovery", label: "Discovery", icon: Globe, end: false },
  { to: "/leads", label: "Leads", icon: Building2, end: false },
  { to: "/campaigns", label: "Campaigns", icon: Mail, end: false },
  { to: "/templates", label: "Templates", icon: FileText, end: false },
  { to: "/integrations", label: "Integrations", icon: Plug, end: false },
  { to: "/settings", label: "Settings", icon: Settings, end: false },
] as const;

export function AppShell() {
  const username = useAuthStore((state) => state.username);
  const authMode = useAuthStore((state) => state.authMode);
  const sessionStatus = useAuthStore((state) => state.sessionStatus);
  const sessionError = useAuthStore((state) => state.sessionError);
  const { logoutMutation } = useAuthActions();
  const { activeJobsCount } = useJobs();

  return (
    <div className="flex min-h-screen bg-background text-foreground">
      <aside className="flex w-60 shrink-0 flex-col border-r bg-card">
        <div className="flex h-14 items-center border-b px-5">
          <span className="text-base font-semibold tracking-tight">CaptureGrid</span>
        </div>

        <nav aria-label="Primary navigation" className="flex-1 space-y-1 p-3">
          {NAV_ITEMS.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors",
                  isActive
                    ? "bg-primary text-primary-foreground"
                    : "text-muted-foreground hover:bg-accent hover:text-accent-foreground",
                )
              }
            >
              <Icon className="h-4 w-4 shrink-0" />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>

        <div className="border-t p-4 text-xs text-muted-foreground">
          Phase 1 Foundation
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 items-center justify-between border-b bg-card px-6">
          <div className="text-sm text-muted-foreground">
            Operator:{" "}
            <span className="font-medium text-foreground">
              {username ?? "operator"}
            </span>
          </div>

          <div className="flex items-center gap-3">
            <Badge variant={activeJobsCount > 0 ? "default" : "secondary"}>
              <Activity className="mr-1.5 h-3 w-3" />
              {activeJobsCount > 0
                ? `${activeJobsCount} active job${activeJobsCount === 1 ? "" : "s"}`
                : "No active jobs"}
            </Badge>

            <Badge variant="outline">Gmail: Not connected</Badge>

            {authMode === "single_user" && (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => logoutMutation.mutate()}
                disabled={logoutMutation.isPending}
              >
                <LogOut className="h-4 w-4" />
                <span>Logout</span>
              </Button>
            )}
          </div>
        </header>

        <main className="flex-1 p-6">
          {sessionStatus === "error" && (
            <div
              role="alert"
              className="mb-4 rounded-md border border-destructive/40 bg-destructive/10 px-4 py-2 text-sm text-destructive"
            >
              Connection warning: unable to refresh session status (
              {sessionError ?? "server unavailable"}).
            </div>
          )}
          <Outlet />
        </main>
      </div>
    </div>
  );
}
