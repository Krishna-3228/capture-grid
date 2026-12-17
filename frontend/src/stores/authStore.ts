import { create } from "zustand";

import type { AuthMode } from "@/types/auth";

export type AuthSessionStatus = "loading" | "authenticated" | "unauthenticated" | "error";

interface AuthState {
  sessionStatus: AuthSessionStatus;
  authenticated: boolean;
  username: string | null;
  authMode: AuthMode;
  initialized: boolean;
  sessionError: string | null;
  setSession: (payload: {
    authenticated: boolean;
    username: string | null;
    authMode: AuthMode;
  }) => void;
  setSessionError: (message: string) => void;
  clearSession: () => void;
}

export const useAuthStore = create<AuthState>((set) => ({
  sessionStatus: "loading",
  authenticated: false,
  username: null,
  authMode: "single_user",
  initialized: false,
  sessionError: null,
  setSession: ({ authenticated, username, authMode }) =>
    set({
      sessionStatus: authenticated ? "authenticated" : "unauthenticated",
      authenticated,
      username,
      authMode,
      initialized: true,
      sessionError: null,
    }),
  setSessionError: (message) =>
    set((state) => ({
      sessionStatus: "error",
      authenticated: state.authenticated,
      username: state.username,
      authMode: state.authMode,
      initialized: true,
      sessionError: message,
    })),
  clearSession: () =>
    set((state) => ({
      sessionStatus: "unauthenticated",
      authenticated: false,
      username: null,
      authMode: state.authMode,
      initialized: true,
      sessionError: null,
    })),
}));
