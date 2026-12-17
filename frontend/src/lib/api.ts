import axios, { type AxiosError, type InternalAxiosRequestConfig } from "axios";

import { useAuthStore } from "@/stores/authStore";
import type { ApiErrorEnvelope } from "@/types/api";

const MUTATING_METHODS = new Set(["post", "put", "patch", "delete"]);
const CSRF_EXEMPT_PATHS = ["/auth/login", "/auth/me"];

export class ApiClientError extends Error {
  readonly status: number | undefined;
  readonly code: string;
  readonly details: Record<string, unknown>;
  readonly requestId: string;

  constructor(params: {
    status?: number;
    code: string;
    message: string;
    details?: Record<string, unknown>;
    requestId?: string;
  }) {
    super(params.message);
    this.name = "ApiClientError";
    this.status = params.status;
    this.code = params.code;
    this.details = params.details ?? {};
    this.requestId = params.requestId ?? "-";
  }
}

export function readCookie(name: string): string | null {
  if (typeof document === "undefined" || !document.cookie) {
    return null;
  }
  const cookies = document.cookie.split(";");
  for (const rawCookie of cookies) {
    const trimmed = rawCookie.trim();
    const separatorIdx = trimmed.indexOf("=");
    if (separatorIdx <= 0) {
      continue;
    }
    const cookieName = trimmed.slice(0, separatorIdx);
    if (cookieName === name) {
      const value = trimmed.slice(separatorIdx + 1);
      try {
        return decodeURIComponent(value);
      } catch {
        return value;
      }
    }
  }
  return null;
}

export function normalizeApiError(error: unknown): ApiClientError {
  if (error instanceof ApiClientError) {
    return error;
  }
  if (axios.isAxiosError(error)) {
    const axiosErr = error as AxiosError<Partial<ApiErrorEnvelope>>;
    const status = axiosErr.response?.status;
    const envelope = axiosErr.response?.data?.error;
    if (envelope && typeof envelope.message === "string") {
      return new ApiClientError({
        status,
        code: envelope.code || "API_ERROR",
        message: envelope.message,
        details: envelope.details ?? {},
        requestId: envelope.request_id ?? "-",
      });
    }
    return new ApiClientError({
      status,
      code: status ? `HTTP_${status}` : "NETWORK_ERROR",
      message: axiosErr.message || "Unexpected network error.",
    });
  }
  return new ApiClientError({
    code: "UNKNOWN_ERROR",
    message: error instanceof Error ? error.message : "An unexpected error occurred.",
  });
}

export const api = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || "http://localhost:8000/api/v1",
  withCredentials: true,
  headers: {
    "Content-Type": "application/json",
  },
});

api.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  const method = (config.method || "get").toLowerCase();
  if (MUTATING_METHODS.has(method)) {
    const csrfToken = readCookie("csrf_token");
    if (csrfToken) {
      config.headers.set("X-CSRF-Token", csrfToken);
    }
  }
  return config;
});

api.interceptors.response.use(
  (response) => response,
  (error: unknown) => {
    const normalized = normalizeApiError(error);
    const requestUrl = axios.isAxiosError(error) ? (error.config?.url ?? "") : "";
    const isExemptPath = CSRF_EXEMPT_PATHS.some((path) => requestUrl.includes(path));

    if (normalized.status === 401 && !isExemptPath) {
      useAuthStore.getState().clearSession();
    }
    return Promise.reject(normalized);
  },
);
