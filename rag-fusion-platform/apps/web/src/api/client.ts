export const DEFAULT_API_BASE = "http://127.0.0.1:8081";

export class ApiError extends Error {
  constructor(message: string, public readonly status: number, public readonly payload?: unknown) {
    super(message);
  }
}

export async function requestJson<T>(
  path: string,
  init: RequestInit = {},
  apiBase = DEFAULT_API_BASE
): Promise<T> {
  const headers = new Headers(init.headers);
  if (!(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(`${apiBase}${path}`, { ...init, headers });
  const text = await response.text();
  const data = text ? JSON.parse(text) : null;
  if (!response.ok) {
    const detail = data?.detail?.message || data?.detail || data?.error || response.statusText;
    throw new ApiError(String(detail), response.status, data);
  }
  return data as T;
}
