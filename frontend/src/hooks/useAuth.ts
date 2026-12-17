import { useEffect } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type ApiClientError } from "@/lib/api";
import { useAuthStore } from "@/stores/authStore";
import type { AuthSessionResponse, LoginPayload, LogoutResponse } from "@/types/auth";

export const AUTH_ME_QUERY_KEY = ["auth", "me"] as const;

export function useAuthSession() {
  const setSession = useAuthStore((state) => state.setSession);
  const setSessionError = useAuthStore((state) => state.setSessionError);
  const clearSession = useAuthStore((state) => state.clearSession);

  const query = useQuery<AuthSessionResponse, ApiClientError>({
    queryKey: AUTH_ME_QUERY_KEY,
    queryFn: async () => {
      const response = await api.get<AuthSessionResponse>("/auth/me");
      return response.data;
    },
    retry: false,
    staleTime: 30_000,
  });

  useEffect(() => {
    if (query.data) {
      setSession({
        authenticated: query.data.authenticated,
        username: query.data.username,
        authMode: query.data.auth_mode,
      });
    } else if (query.isError && query.error) {
      if (query.error.status === 401) {
        clearSession();
      } else {
        setSessionError(query.error.message);
      }
    }
  }, [query.data, query.isError, query.error, setSession, setSessionError, clearSession]);

  return query;
}

export function useAuthActions() {
  const queryClient = useQueryClient();
  const setSession = useAuthStore((state) => state.setSession);
  const clearSession = useAuthStore((state) => state.clearSession);

  const loginMutation = useMutation<AuthSessionResponse, ApiClientError, LoginPayload>({
    mutationFn: async (payload) => {
      const response = await api.post<AuthSessionResponse>("/auth/login", payload);
      return response.data;
    },
    onSuccess: (data) => {
      setSession({
        authenticated: data.authenticated,
        username: data.username,
        authMode: data.auth_mode,
      });
      queryClient.setQueryData(AUTH_ME_QUERY_KEY, data);
    },
  });

  const logoutMutation = useMutation<LogoutResponse, ApiClientError, void>({
    mutationFn: async () => {
      const response = await api.post<LogoutResponse>("/auth/logout");
      return response.data;
    },
    onSettled: () => {
      clearSession();
      queryClient.setQueryData<AuthSessionResponse>(AUTH_ME_QUERY_KEY, (prev) => ({
        authenticated: false,
        username: null,
        auth_mode: prev?.auth_mode ?? "single_user",
      }));
      queryClient.removeQueries({ queryKey: ["jobs"] });
    },
  });

  return { loginMutation, logoutMutation };
}
