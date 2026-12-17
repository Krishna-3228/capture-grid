export type AuthMode = "single_user" | "disabled";

export interface AuthSessionResponse {
  authenticated: boolean;
  username: string | null;
  auth_mode: AuthMode;
}

export interface LoginPayload {
  username: string;
  password: string;
}

export interface LogoutResponse {
  authenticated: boolean;
}
