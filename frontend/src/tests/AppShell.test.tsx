import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { AxiosAdapter, InternalAxiosRequestConfig } from "axios";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import { AppRoutes, default as App } from "@/App";
import { ApiClientError, api } from "@/lib/api";
import { useAuthStore } from "@/stores/authStore";

function renderWithProviders(initialPath = "/") {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialPath]}>
        <AppRoutes />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("CaptureGrid Phase 1 AppShell & Auth Routing", () => {
  it("redirects unauthenticated users in single_user mode to /login", () => {
    useAuthStore.getState().setSession({
      authenticated: false,
      username: null,
      authMode: "single_user",
    });

    renderWithProviders("/");

    expect(screen.getByText("CaptureGrid Sign In")).toBeInTheDocument();
    expect(screen.getByLabelText("Username")).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toBeInTheDocument();
  });

  it("renders AppShell navigation, operator label, and active jobs badge when authenticated", async () => {
    useAuthStore.getState().setSession({
      authenticated: true,
      username: "operator",
      authMode: "single_user",
    });

    const getSpy = vi.spyOn(api, "get").mockResolvedValueOnce({
      data: {
        items: [
          {
            id: "11111111-1111-1111-1111-111111111111",
            job_type: "system_health_ping",
            status: "running",
            total_items: 3,
            processed_items: 1,
            succeeded_items: 1,
            failed_items: 0,
            retry_count: 0,
            current_stage: "step_1_of_3",
            cancel_requested: false,
            error_summary: null,
            dispatched_at: null,
            started_at: null,
            completed_at: null,
            created_at: "2026-12-17T00:00:00Z",
            updated_at: "2026-12-17T00:00:00Z",
          },
        ],
        total: 1,
        page: 1,
        page_size: 25,
        total_pages: 1,
      },
    });

    renderWithProviders("/");

    expect(screen.getByText("CaptureGrid")).toBeInTheDocument();
    expect(screen.getByText("operator")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Dashboard" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Discovery" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Leads" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Campaigns" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Templates" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Integrations" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Settings" })).toBeInTheDocument();
    expect(screen.getByText("Gmail: Not connected")).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByText("1 active job")).toBeInTheDocument();
    });

    getSpy.mockRestore();
  });

  it("attaches X-CSRF-Token on mutating requests and normalizes backend errors", async () => {
    document.cookie = "csrf_token=csrf-secret-value; path=/";
    useAuthStore.getState().setSession({
      authenticated: true,
      username: "operator",
      authMode: "single_user",
    });

    const recordedConfigs: InternalAxiosRequestConfig[] = [];
    const originalAdapter = api.defaults.adapter;
    const mockAdapter: AxiosAdapter = async (config) => {
      recordedConfigs.push(config);
      if (config.url === "/jobs/bad/cancel") {
        return Promise.reject({
          isAxiosError: true,
          config,
          message: "Request failed with status code 401",
          response: {
            status: 401,
            data: {
              error: {
                code: "TOKEN_REVOKED",
                message: "Authentication token has been revoked.",
                details: {},
                request_id: "req_abc123",
              },
            },
          },
        });
      }
      return {
        data: { ok: true },
        status: 200,
        statusText: "OK",
        headers: {},
        config,
      };
    };
    api.defaults.adapter = mockAdapter;

    try {
      await api.get("/health/live");
      await api.post("/jobs/123/cancel");

      expect(recordedConfigs[0]?.headers.get("X-CSRF-Token")).toBeUndefined();
      expect(recordedConfigs[1]?.headers.get("X-CSRF-Token")).toBe("csrf-secret-value");

      await expect(api.post("/jobs/bad/cancel")).rejects.toMatchObject({
        name: "ApiClientError",
        code: "TOKEN_REVOKED",
        message: "Authentication token has been revoked.",
        requestId: "req_abc123",
        status: 401,
      } satisfies Partial<ApiClientError>);

      expect(useAuthStore.getState().authenticated).toBe(false);
    } finally {
      api.defaults.adapter = originalAdapter;
    }
  });

  it("displays inline error on login failure and clears session on logout", async () => {
    useAuthStore.getState().setSession({
      authenticated: false,
      username: null,
      authMode: "single_user",
    });

    const postSpy = vi
      .spyOn(api, "post")
      .mockRejectedValueOnce(
        new ApiClientError({
          status: 401,
          code: "INVALID_CREDENTIALS",
          message: "Invalid username or password.",
        }),
      )
      .mockResolvedValueOnce({
        data: { authenticated: true, username: "operator", auth_mode: "single_user" },
      })
      .mockResolvedValueOnce({ data: { authenticated: false } });

    const getSpy = vi.spyOn(api, "get").mockResolvedValue({
      data: { items: [], total: 0, page: 1, page_size: 25, total_pages: 0 },
    });

    try {
      renderWithProviders("/");

      fireEvent.change(screen.getByLabelText("Password"), {
        target: { value: "wrong-password" },
      });
      fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

      await waitFor(() => {
        expect(screen.getByRole("alert")).toHaveTextContent("Invalid username or password.");
      });

      fireEvent.change(screen.getByLabelText("Password"), {
        target: { value: "valid-password" },
      });
      fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

      await waitFor(() => {
        expect(screen.getByRole("heading", { name: "Dashboard" })).toBeInTheDocument();
      });

      fireEvent.click(screen.getByRole("button", { name: "Logout" }));

      await waitFor(() => {
        expect(screen.getByText("CaptureGrid Sign In")).toBeInTheDocument();
      });
      expect(useAuthStore.getState().authenticated).toBe(false);
    } finally {
      postSpy.mockRestore();
      getSpy.mockRestore();
    }
  });

  it("distinguishes 401 unauthenticated from 5xx/network outage and supports retry", async () => {
    const queryClient = new QueryClient({
      defaultOptions: {
        queries: { retry: false },
        mutations: { retry: false },
      },
    });

    const getSpy = vi
      .spyOn(api, "get")
      .mockRejectedValueOnce(
        new ApiClientError({
          status: 503,
          code: "AUTH_STORE_UNAVAILABLE",
          message: "Authentication revocation store unavailable.",
        }),
      )
      .mockResolvedValueOnce({
        data: { authenticated: true, username: "operator", auth_mode: "single_user" },
      })
      .mockResolvedValueOnce({
        data: { items: [], total: 0, page: 1, page_size: 25, total_pages: 0 },
      });

    try {
      render(
        <QueryClientProvider client={queryClient}>
          <MemoryRouter initialEntries={["/"]}>
            <App />
          </MemoryRouter>
        </QueryClientProvider>,
      );

      // Should surface connection error rather than redirecting to /login
      await waitFor(() => {
        expect(screen.getByText("Backend Connection Error")).toBeInTheDocument();
      });
      expect(screen.getByRole("alert")).toHaveTextContent(
        "Authentication revocation store unavailable.",
      );
      expect(useAuthStore.getState().sessionStatus).toBe("error");

      // Retrying connection recovers cleanly to Dashboard
      fireEvent.click(screen.getByRole("button", { name: "Retry Connection" }));
      await waitFor(() => {
        expect(screen.getByRole("heading", { name: "Dashboard" })).toBeInTheDocument();
      });
      expect(useAuthStore.getState().sessionStatus).toBe("authenticated");
    } finally {
      getSpy.mockRestore();
    }
  });

  it("preserves active session on background 5xx/network error and treats 401 as unauthenticated", async () => {
    useAuthStore.getState().setSession({
      authenticated: true,
      username: "operator",
      authMode: "single_user",
    });

    const queryClient = new QueryClient({
      defaultOptions: {
        queries: { retry: false },
        mutations: { retry: false },
      },
    });

    const getSpy = vi.spyOn(api, "get").mockImplementation(async (url) => {
      if (url === "/auth/me") {
        throw new ApiClientError({
          code: "NETWORK_ERROR",
          message: "Network Error",
        });
      }
      return {
        data: { items: [], total: 0, page: 1, page_size: 25, total_pages: 0 },
      };
    });

    try {
      render(
        <QueryClientProvider client={queryClient}>
          <MemoryRouter initialEntries={["/"]}>
            <App />
          </MemoryRouter>
        </QueryClientProvider>,
      );

      await waitFor(() => {
        expect(screen.getByRole("alert")).toHaveTextContent(
          "Connection warning: unable to refresh session status (Network Error).",
        );
      });
      expect(screen.getByRole("heading", { name: "Dashboard" })).toBeInTheDocument();
      expect(useAuthStore.getState().authenticated).toBe(true);

      // Explicit 401 on /auth/me clears session cleanly and redirects to /login
      getSpy.mockRejectedValueOnce(
        new ApiClientError({
          status: 401,
          code: "UNAUTHENTICATED",
          message: "Authentication required.",
        }),
      );
      await queryClient.refetchQueries({ queryKey: ["auth", "me"] });
      await waitFor(() => {
        expect(screen.getByText("CaptureGrid Sign In")).toBeInTheDocument();
      });
      expect(useAuthStore.getState().sessionStatus).toBe("unauthenticated");
    } finally {
      getSpy.mockRestore();
    }
  });
});
