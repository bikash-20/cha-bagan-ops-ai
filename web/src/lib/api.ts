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

export async function apiFetch<T>(
  path: string,
  opts: RequestInit & { token?: string | null } = {},
): Promise<T> {
  const { token, headers, ...rest } = opts;
  const merged = new Headers(headers);
  if (!merged.has("Content-Type") && rest.body) {
    merged.set("Content-Type", "application/json");
  }
  if (token) {
    merged.set("Authorization", `Bearer ${token}`);
  }

  const resp = await fetch(path, { ...rest, headers: merged, cache: "no-store" });
  const text = await resp.text();
  let parsed: Record<string, unknown> = {};
  try {
    parsed = text ? (JSON.parse(text) as Record<string, unknown>) : {};
  } catch {
    parsed = { message: text };
  }

  if (!resp.ok) {
    throw new ApiError(
      resp.status,
      String(parsed.error ?? `HTTP_${resp.status}`),
      String(parsed.message ?? resp.statusText),
      String(parsed.detail ?? ""),
    );
  }
  return parsed as T;
}
