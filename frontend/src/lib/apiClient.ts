export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");

export function apiUrl(path: string) {
  return `${apiBaseUrl}${path.startsWith("/") ? path : `/${path}`}`;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function firstErrorMessage(value: unknown): string | undefined {
  if (typeof value === "string") return value;
  if (Array.isArray(value)) {
    for (const item of value) {
      const message = firstErrorMessage(item);
      if (message) return message;
    }
  }
  if (isRecord(value)) {
    for (const item of Object.values(value)) {
      const message = firstErrorMessage(item);
      if (message) return message;
    }
  }
  return undefined;
}

export async function readApiResponse(response: Response): Promise<unknown> {
  const text = await response.text();
  let payload: unknown;

  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      throw new ApiError(
        response.ok ? "The API returned an invalid response." : `Request failed (${response.status}).`,
        response.status,
      );
    }
  }

  if (!response.ok) {
    const message = firstErrorMessage(isRecord(payload) && "detail" in payload ? payload.detail : payload);
    throw new ApiError(
      message ?? `Request failed (${response.status}).`,
      response.status,
    );
  }

  return payload;
}

export function isRecordValue(value: unknown): value is Record<string, unknown> {
  return isRecord(value);
}
