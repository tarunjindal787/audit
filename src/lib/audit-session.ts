const SCAN_ID_KEY = "webrate:lastScanId";
const EVALUATION_ID_KEY = "webrate:lastEvaluationId";
const SCAN_CHANGED_EVENT = "webrate:scan-changed";

let currentScanId: string | null = null;

function readSessionValue(key: string): string | null {
  try {
    return sessionStorage.getItem(key);
  } catch {
    return null;
  }
}

export function readCompletedScanId(): string | null {
  return currentScanId ?? readSessionValue(SCAN_ID_KEY);
}

export function saveCompletedScanId(scanId: string) {
  currentScanId = scanId;
  try {
    sessionStorage.setItem(SCAN_ID_KEY, scanId);
    sessionStorage.removeItem(EVALUATION_ID_KEY);
  } catch {
    // The current scan remains available during client-side navigation.
  }
  window.dispatchEvent(new Event(SCAN_CHANGED_EVENT));
}

export function subscribeToCompletedScan(listener: () => void) {
  window.addEventListener(SCAN_CHANGED_EVENT, listener);
  return () => window.removeEventListener(SCAN_CHANGED_EVENT, listener);
}

export function readEvaluationId(): string | null {
  return readSessionValue(EVALUATION_ID_KEY);
}

export function saveEvaluationId(evaluationId: string) {
  try {
    sessionStorage.setItem(EVALUATION_ID_KEY, evaluationId);
  } catch {
    // The evaluation is already available in React state for this visit.
  }
}
