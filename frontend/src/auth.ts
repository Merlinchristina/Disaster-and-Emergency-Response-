export type AppRole =
  | "Platform Administrator"
  | "Administrator"
  | "Organization Administrator"
  | "Dispatcher"
  | "Field Responder"
  | "Community Coordinator"
  | "Volunteer";

export interface User {
  id: number;
  email: string;
  full_name: string;
  name?: string;
  role: AppRole;
  created_at: string;
  last_login?: string | null;
  token?: string | null;
  organization_id?: number | null;
  organization_name?: string | null;
  organization_code?: string | null;
  community_id?: number | null;
  community_name?: string | null;
}

/**
 * Resolves the backend API base URL:
 * - If VITE_API_BASE_URL is explicitly configured, use it.
 * - In browser environments without an explicit env variable, default to "" (relative path).
 *   This ensures all API calls route through Vite's dev proxy (/api -> http://127.0.0.1:8000),
 *   eliminating CORS preflight issues, localhost/127.0.0.1 mismatches, and cookie partitioning.
 * - Defaults to http://127.0.0.1:8000 in non-browser or test runner environments.
 */
export function getApiBaseUrl(): string {
  const envUrl = import.meta.env?.VITE_API_BASE_URL;
  if (typeof envUrl === "string" && envUrl.trim() !== "") {
    return envUrl.trim().replace(/\/+$/, "");
  }
  if (typeof window !== "undefined" && window.location) {
    return "";
  }
  return "http://127.0.0.1:8000";
}

export const API_BASE = getApiBaseUrl();
const TOKEN_STORAGE_KEY = "resq_auth_token";

export function getStoredAuthToken(): string | null {
  try {
    return sessionStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setStoredAuthToken(token: string | null | undefined): void {
  try {
    if (token) {
      sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      sessionStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // Ignore storage errors in restricted contexts
  }
}

export function getAuthHeaders(extraHeaders: Record<string, string> = {}): Record<string, string> {
  const token = getStoredAuthToken();
  if (token) {
    return {
      ...extraHeaders,
      Authorization: `Bearer ${token}`,
    };
  }
  return extraHeaders;
}

export async function fetchCurrentUser(): Promise<User | null> {
  try {
    const headers = getAuthHeaders();
    const res = await fetch(`${API_BASE}/api/auth/me`, {
      method: "GET",
      headers,
      credentials: "include",
    });
    if (!res.ok) {
      if (res.status === 401) {
        setStoredAuthToken(null);
      }
      return null;
    }
    const user = (await res.json()) as User;
    if (user.token) {
      setStoredAuthToken(user.token);
    }
    return user;
  } catch {
    return null;
  }
}

export async function logoutUser(): Promise<void> {
  try {
    const headers = getAuthHeaders();
    await fetch(`${API_BASE}/api/auth/logout`, {
      method: "POST",
      headers,
      credentials: "include",
    });
  } catch {
    // Ignore network error on logout
  } finally {
    setStoredAuthToken(null);
  }
}
