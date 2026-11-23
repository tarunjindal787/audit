export type UrlValidationResult =
  | { ok: true; normalizedUrl: string }
  | { ok: false; error: string };

/**
 * Validates URL syntax and adds HTTPS when the input omits a protocol.
 * The scanning backend resolves the hostname and checks address eligibility.
 */
export function validateAndNormalizeUrl(input: string): UrlValidationResult {
  const trimmed = input.trim();

  if (!trimmed) {
    return { ok: false, error: "Please enter a website URL." };
  }

  if (/\s/.test(trimmed)) {
    return { ok: false, error: "URLs can't contain spaces. Check for typos and try again." };
  }

  if (/^[a-z][a-z0-9+.-]*:\/\//i.test(trimmed) && !/^https?:\/\//i.test(trimmed)) {
    return { ok: false, error: "Only http and https websites are supported." };
  }

  const candidate = /^https?:\/\//i.test(trimmed) ? trimmed : `https://${trimmed}`;

  let parsed: URL;
  try {
    parsed = new URL(candidate);
  } catch {
    return {
      ok: false,
      error: "That doesn't look like a valid URL. Try something like yourwebsite.com",
    };
  }

  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    return { ok: false, error: "Only http and https websites are supported." };
  }

  if (parsed.username || parsed.password) {
    return { ok: false, error: "Enter a public website URL without credentials." };
  }

  const hostname = parsed.hostname.toLowerCase().replace(/\.$/, "");
  const ipv6Literal = hostname.startsWith("[") && hostname.endsWith("]");
  const dottedHostname = hostname.includes(".") && hostname.split(".").every(Boolean);
  if (!ipv6Literal && hostname !== "localhost" && !dottedHostname) {
    return { ok: false, error: "Please enter a valid domain, e.g. yourwebsite.com" };
  }

  parsed.hostname = hostname;

  return { ok: true, normalizedUrl: parsed.toString() };
}
