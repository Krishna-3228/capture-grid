import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

import { useAuthStore } from "@/stores/authStore";

afterEach(() => {
  cleanup();
  document.cookie = "csrf_token=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
  useAuthStore.setState({
    sessionStatus: "loading",
    authenticated: false,
    username: null,
    authMode: "single_user",
    initialized: false,
    sessionError: null,
  });
});
