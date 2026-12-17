import { create } from "zustand";

import type { AuthMode } from "@/types/auth";

interface AuthState {
  authenticated: boolean;
  username: string | null;
  authMode: AuthMode;
  initialized: boolean;
  setSession: (payload: {
    authenticated: boolean;
    username: string | null;
    authMode: AuthMode;
  }) => void;
  clearSession: () => void;
}

export const useAuthStore = create<AuthState>((set) => ({
  authenticated: false,
  username: null,
  authMode: "single_user",
  initialized: false,
  setSession: ({ authenticated, username, authMode }) =>
    set({
      authenticated,
      username,
      authMode,
      initialized: true,
    }),
  clearSession: () =>
    set((state) => ({
      authenticated: false,
      username: null,
      authMode: state.authMode,
      initialized: true,
    })),
}));
