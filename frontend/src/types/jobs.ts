export type JobStatus = "pending" | "running" | "completed" | "failed" | "cancelled";

export interface BackgroundJobSummary {
  id: string;
  job_type: string;
  status: JobStatus;
  total_items: number;
  processed_items: number;
  succeeded_items: number;
  failed_items: number;
  retry_count: number;
  current_stage: string | null;
  cancel_requested: boolean;
  error_summary: string | null;
  dispatched_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}
