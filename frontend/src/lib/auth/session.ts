const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type AuthSession = {
  accessToken: string | null;
  csrfToken: string | null;
};

let memorySession: AuthSession = { accessToken: null, csrfToken: null };
let refreshPromise: Promise<AuthSession | null> | null = null;

export function getMemorySession(): AuthSession {
  return memorySession;
}

export function clearMemorySession(): void {
  memorySession = { accessToken: null, csrfToken: null };
}

export function buildAuthHeaders(session: AuthSession): Record<string, string> {
  const headers: Record<string, string> = { "X-Client-Platform": "web" };
  if (session.csrfToken) {
    headers["X-CSRF-Token"] = session.csrfToken;
  }
  if (session.accessToken) {
    headers.Authorization = `Bearer ${session.accessToken}`;
  }
  return headers;
}

function readCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : null;
}

async function refreshOnce(): Promise<Response> {
  const csrf = readCookie("csrf_token");
  return fetch(`${API_URL}/api/v1/auth/refresh`, {
    method: "POST",
    credentials: "include",
    headers: buildAuthHeaders({ accessToken: null, csrfToken: csrf }),
  });
}

export async function bootstrapRefresh(): Promise<AuthSession | null> {
  if (refreshPromise) return refreshPromise;
  refreshPromise = (async () => {
    let response = await refreshOnce();
    if (response.status === 409) {
      await new Promise((r) => setTimeout(r, 500));
      response = await refreshOnce();
    }
    if (!response.ok) {
      clearMemorySession();
      return null;
    }
    const data = await response.json();
    const nextCsrf = readCookie("csrf_token");
    memorySession = { accessToken: data.access_token, csrfToken: nextCsrf };
    return memorySession;
  })().finally(() => {
    refreshPromise = null;
  });
  return refreshPromise;
}

export async function login(email: string, password: string): Promise<AuthSession> {
  const response = await fetch(`${API_URL}/api/v1/auth/login`, {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      "X-Client-Platform": "web",
    },
    body: JSON.stringify({ email, password }),
  });
  if (!response.ok) {
    throw new Error("Login failed");
  }
  const data = await response.json();
  const csrf = readCookie("csrf_token");
  memorySession = { accessToken: data.access_token, csrfToken: csrf };
  return memorySession;
}

export async function logout(): Promise<void> {
  const csrf = readCookie("csrf_token");
  await fetch(`${API_URL}/api/v1/auth/logout`, {
    method: "POST",
    credentials: "include",
    headers: buildAuthHeaders({ accessToken: memorySession.accessToken, csrfToken: csrf }),
  });
  clearMemorySession();
}

export async function fetchMe(accessToken: string) {
  const response = await fetch(`${API_URL}/api/v1/me`, {
    headers: { Authorization: `Bearer ${accessToken}` },
  });
  if (!response.ok) throw new Error("Me failed");
  return response.json();
}
