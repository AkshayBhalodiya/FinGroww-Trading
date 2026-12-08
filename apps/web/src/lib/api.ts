export function getApiBase(): string {
  if (typeof window === "undefined") {
    return process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8788";
  }
  const host = window.location.hostname;
  if (host === "127.0.0.1" || host === "localhost") {
    return process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8788";
  }
  return process.env.NEXT_PUBLIC_API_URL || "https://api.fingroww.tech";
}

export function getAccessToken(): string {
  if (typeof window === "undefined") return "";
  try {
    return localStorage.getItem("fg_access_token") || "";
  } catch {
    return "";
  }
}

export function getAuthUser(): Record<string, any> | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = localStorage.getItem("fg_auth_user");
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function saveAuthSession(data: Record<string, any>): void {
  if (typeof window === "undefined") return;
  if (data.access_token) localStorage.setItem("fg_access_token", data.access_token);
  if (data.refresh_token) localStorage.setItem("fg_refresh_token", data.refresh_token);
  if (data.user) {
    localStorage.setItem("fg_auth_user", JSON.stringify(data.user));
    window.dispatchEvent(new Event("fg-auth-changed"));
  }
}

export function clearAuthSession(): void {
  if (typeof window === "undefined") return;
  localStorage.removeItem("fg_access_token");
  localStorage.removeItem("fg_refresh_token");
  localStorage.removeItem("fg_auth_user");
  window.dispatchEvent(new Event("fg-auth-changed"));
}

const inFlight = new Map<string, Promise<any>>();
const shortCache = new Map<string, { ts: number; data: any }>();

async function tryRefresh(): Promise<boolean> {
  if (typeof window === "undefined") return false;
  const rt = localStorage.getItem("fg_refresh_token");
  if (!rt) return false;
  try {
    const res = await fetch(`${getApiBase()}/api/v2/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: rt }),
    });
    if (!res.ok) return false;
    const data = await res.json();
    saveAuthSession(data);
    return true;
  } catch {
    return false;
  }
}

export async function apiRequest<T = any>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const method = (options.method || "GET").toUpperCase();
  if (method === "GET") {
    const c = shortCache.get(path);
    if (c && Date.now() - c.ts < 4000) return c.data as T;
    if (inFlight.has(path)) return inFlight.get(path) as Promise<T>;
  }

  const exec = async (): Promise<T> => {
    const token = getAccessToken();
    const headers: Record<string, string> = {
      "Content-Type": "application/json",
      ...(options.headers as Record<string, string>),
    };
    if (token) headers.Authorization = `Bearer ${token}`;

    let res = await fetch(`${getApiBase()}${path}`, { ...options, headers });
    if (res.status === 401 && !path.includes("/auth/")) {
      const refreshed = await tryRefresh();
      if (refreshed) {
        headers.Authorization = `Bearer ${getAccessToken()}`;
        res = await fetch(`${getApiBase()}${path}`, { ...options, headers });
      }
    }

    const json = await res.json().catch(() => ({ ok: false, error: "Invalid server response" }));
    if (!res.ok) {
      throw new Error(json.error || `Request failed (${res.status})`);
    }
    if (method === "GET") {
      shortCache.set(path, { ts: Date.now(), data: json });
    }
    return json as T;
  };

  if (method === "GET") {
    const p = exec().finally(() => inFlight.delete(path));
    inFlight.set(path, p);
    return p;
  }
  return exec();
}
