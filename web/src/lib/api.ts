export class ApiError extends Error {
  status: number;
  code: string;
  detail: string;

  constructor(status: number, code: string, message: string, detail = "") {
    super(message);
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

export interface SlowRequestSnapshot {
  id: string;
  path: string;
  startedAt: number;
}

type SlowListener = (slow: SlowRequestSnapshot[]) => void;
type AuthErrorListener = (err: ApiError, path: string) => void;

const inFlightControllers = new Map<string, { controller: AbortController; path: string; startedAt: number; slow: boolean }>();
const slowListeners = new Set<SlowListener>();
const authErrorListeners = new Set<AuthErrorListener>();
let reqSeq = 0;

function notifySlowListeners() {
  const slowList: SlowRequestSnapshot[] = [];
  for (const [id, entry] of inFlightControllers.entries()) {
    if (entry.slow) {
      slowList.push({ id, path: entry.path, startedAt: entry.startedAt });
    }
  }
  for (const fn of slowListeners) {
    fn(slowList);
  }
}

export function subscribeSlowRequests(fn: SlowListener): () => void {
  slowListeners.add(fn);
  return () => {
    slowListeners.delete(fn);
  };
}

export function subscribeAuthErrors(fn: AuthErrorListener): () => void {
  authErrorListeners.add(fn);
  return () => {
    authErrorListeners.delete(fn);
  };
}

export function cancelAllSlowRequests(): number {
  let cancelled = 0;
  for (const [id, entry] of inFlightControllers.entries()) {
    if (entry.slow) {
      entry.controller.abort(new DOMException("Cancelled by operator", "AbortError"));
      inFlightControllers.delete(id);
      cancelled += 1;
    }
  }
  notifySlowListeners();
  return cancelled;
}

export async function apiFetch<T>(
  path: string,
  opts: RequestInit & { token?: string | null; silentAuth?: boolean; timeoutMs?: number } = {},
): Promise<T> {
  const { token, headers, signal: externalSignal, silentAuth = false, timeoutMs = 45000, ...rest } = opts;
  const merged = new Headers(headers);
  if (!merged.has("Content-Type") && rest.body) {
    merged.set("Content-Type", "application/json");
  }
  if (token) {
    merged.set("Authorization", `Bearer ${token}`);
  }

  const reqId = `req-${++reqSeq}`;
  const controller = new AbortController();
  const startedAt = Date.now();
  inFlightControllers.set(reqId, { controller, path, startedAt, slow: false });

  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort(externalSignal.reason);
    } else {
      externalSignal.addEventListener("abort", () => controller.abort(externalSignal.reason), { once: true });
    }
  }

  const slowTimer = setTimeout(() => {
    const entry = inFlightControllers.get(reqId);
    if (entry) {
      entry.slow = true;
      notifySlowListeners();
    }
  }, 2500);

  const hardTimeout = setTimeout(() => {
    controller.abort(new DOMException("Request timed out", "TimeoutError"));
  }, timeoutMs);

  try {
    const resp = await fetch(path, {
      ...rest,
      headers: merged,
      cache: "no-store",
      signal: controller.signal,
    });
    const text = await resp.text();
    let parsed: Record<string, unknown> = {};
    try {
      parsed = text ? (JSON.parse(text) as Record<string, unknown>) : {};
    } catch {
      parsed = { message: text };
    }

    if (!resp.ok) {
      const apiErr = new ApiError(
        resp.status,
        String(parsed.error ?? `HTTP_${resp.status}`),
        String(parsed.message ?? resp.statusText),
        String(parsed.detail ?? ""),
      );
      if (!silentAuth && (resp.status === 401 || resp.status === 403)) {
        for (const fn of authErrorListeners) {
          fn(apiErr, path);
        }
      }
      throw apiErr;
    }
    return parsed as T;
  } catch (err) {
    if (err instanceof ApiError) {
      throw err;
    }
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new ApiError(499, "REQUEST_CANCELLED", "Request cancelled by operator", path);
    }
    if (err instanceof DOMException && err.name === "TimeoutError") {
      throw new ApiError(408, "REQUEST_TIMEOUT", "Request exceeded timeout budget", path);
    }
    throw err;
  } finally {
    clearTimeout(slowTimer);
    clearTimeout(hardTimeout);
    const wasSlow = inFlightControllers.get(reqId)?.slow ?? false;
    inFlightControllers.delete(reqId);
    if (wasSlow) {
      notifySlowListeners();
    }
  }
}

export async function apiFetchText(path: string, opts: RequestInit = {}): Promise<string> {
  const resp = await fetch(path, { ...opts, cache: "no-store" });
  const text = await resp.text();
  if (!resp.ok) {
    throw new ApiError(resp.status, `HTTP_${resp.status}`, resp.statusText, text);
  }
  return text;
}
