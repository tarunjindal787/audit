const STORAGE_KEY = "webrate:lastSubmittedUrl";

/** Keeps the submitted URL available to the scanning page in this tab. */
export function storeSubmittedUrl(url: string) {
  try {
    sessionStorage.setItem(STORAGE_KEY, url);
  } catch {
    // sessionStorage unavailable (e.g. private browsing) — safe to ignore.
  }
}

export function readSubmittedUrl(): string | null {
  try {
    return sessionStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}
