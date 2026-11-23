/**
 * Typed client for the Phase 2 scanning backend. The backend URL is never hardcoded — it comes
 * from NEXT_PUBLIC_API_URL, which is unset in any environment where the backend hasn't been
 * deployed yet (every call below fails fast and clearly in that case, rather than hanging).
 */

const configuredBaseUrl = process.env.NEXT_PUBLIC_API_URL?.trim();
export const API_BASE_URL = configuredBaseUrl ? configuredBaseUrl.replace(/\/+$/, "") : null;
const REQUEST_TIMEOUT_MS = 20_000;

export type ScanStatusValue = "queued" | "running" | "completed" | "failed";

export interface ScanErrorBody {
  code: string;
  message: string;
}

export interface StartScanResponse {
  scan_id: string;
  status: ScanStatusValue;
}

export interface ScanStatusResponse {
  scan_id: string;
  status: ScanStatusValue;
  progress: number;
  current_stage: string;
  error: ScanErrorBody | null;
}

export class ScanApiError extends Error {
  code: string;
  constructor(code: string, message: string) {
    super(message);
    this.code = code;
    this.name = "ScanApiError";
  }
}

function requireBaseUrl(): string {
  if (API_BASE_URL === null) {
    throw new ScanApiError(
      "backend_not_configured",
      "Set NEXT_PUBLIC_API_URL in .env.local to the FastAPI server URL and restart the frontend, then retry.",
    );
  }
  return API_BASE_URL;
}

async function parseErrorBody(res: Response): Promise<ScanErrorBody> {
  try {
    const body = await res.json();
    const detail = body?.detail;
    if (detail?.code && detail?.message) return detail as ScanErrorBody;
    return { code: "unknown_error", message: typeof detail === "string" ? detail : `Request failed (${res.status}).` };
  } catch {
    return { code: "unknown_error", message: `Request failed (${res.status}).` };
  }
}

export async function startScan(url: string): Promise<StartScanResponse> {
  const base = requireBaseUrl();
  let res: Response;
  try {
    res = await fetch(`${base}/api/scans`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    });
  } catch {
    throw new ScanApiError("backend_unreachable", "Could not reach the scanning backend. Make sure the FastAPI server is running, then retry.");
  }
  if (!res.ok) {
    const err = await parseErrorBody(res);
    throw new ScanApiError(err.code, err.message);
  }
  return res.json();
}

export async function getScanStatus(scanId: string): Promise<ScanStatusResponse> {
  const base = requireBaseUrl();
  let res: Response;
  try {
    res = await fetch(`${base}/api/scans/${encodeURIComponent(scanId)}/status`, {
      cache: "no-store",
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    });
  } catch {
    throw new ScanApiError("backend_unreachable", "Lost contact with the scanning backend.");
  }
  if (!res.ok) {
    const err = await parseErrorBody(res);
    throw new ScanApiError(err.code, err.message);
  }
  return res.json();
}

export function isBackendConfigured(): boolean {
  return API_BASE_URL !== null;
}

// The raw evidence payload is read defensively by the Raw Scan view.
export interface ScanResultsPayload {
  scan_id: string;
  status: ScanStatusValue;
  results: Record<string, unknown> | null;
  error: ScanErrorBody | null;
}

export async function getScanResults(scanId: string): Promise<ScanResultsPayload> {
  const base = requireBaseUrl();
  let res: Response;
  try {
    res = await fetch(`${base}/api/scans/${encodeURIComponent(scanId)}/results`, {
      cache: "no-store",
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    });
  } catch {
    throw new ScanApiError("backend_unreachable", "Could not reach the scanning backend.");
  }
  if (!res.ok) {
    const err = await parseErrorBody(res);
    throw new ScanApiError(err.code, err.message);
  }
  return res.json();
}

export function screenshotSrc(url: string | null | undefined): string | null {
  if (!url || API_BASE_URL === null) return null;
  return `${API_BASE_URL}${url}`;
}
