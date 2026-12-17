import { useQuery } from "@tanstack/react-query";

import { api, type ApiClientError } from "@/lib/api";
import { useAuthStore } from "@/stores/authStore";
import type { PaginatedResponse } from "@/types/api";
import type { BackgroundJobSummary } from "@/types/jobs";

export const JOBS_QUERY_KEY = ["jobs", "list"] as const;

export function useJobs() {
  const authenticated = useAuthStore((state) => state.authenticated);
  const authMode = useAuthStore((state) => state.authMode);
  const canFetch = authenticated || authMode === "disabled";

  const query = useQuery<PaginatedResponse<BackgroundJobSummary>, ApiClientError>({
    queryKey: JOBS_QUERY_KEY,
    queryFn: async () => {
      const response = await api.get<PaginatedResponse<BackgroundJobSummary>>("/jobs", {
        params: { page: 1, page_size: 25 },
      });
      return response.data;
    },
    enabled: canFetch,
    refetchInterval: (currentQuery) => {
      const items = currentQuery.state.data?.items;
      const hasActive = items?.some(
        (job) => job.status === "pending" || job.status === "running",
      );
      return hasActive ? 3000 : false;
    },
  });

  const activeJobsCount =
    query.data?.items.filter(
      (job) => job.status === "pending" || job.status === "running",
    ).length ?? 0;

  return { ...query, activeJobsCount };
}
