import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { useJobs } from "@/hooks/useJobs";

export function DashboardPage() {
  const { data, activeJobsCount } = useJobs();

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Dashboard</h1>
        <p className="text-sm text-muted-foreground">
          Phase 1 application shell and background infrastructure overview.
        </p>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Platform Status</CardTitle>
            <CardDescription>Core backend and session shell initialized.</CardDescription>
          </CardHeader>
          <CardContent className="text-sm text-muted-foreground">
            Lead discovery, validation, AI classification, and campaign outreach modules
            will appear here in Phases 2–5.
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Background Jobs</CardTitle>
            <CardDescription>Live worker status from /api/v1/jobs</CardDescription>
          </CardHeader>
          <CardContent className="space-y-1 text-sm">
            <div>
              Total recorded jobs:{" "}
              <span className="font-medium text-foreground">{data?.total ?? 0}</span>
            </div>
            <div>
              Pending / running jobs:{" "}
              <span className="font-medium text-foreground">{activeJobsCount}</span>
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
