"""
URL validation and SSRF defense.

The API validates submitted URLs and the Playwright route handler checks
intercepted document URLs. These checks run before Chromium connects.
Chromium resolves addresses independently and can make requests outside that
handler, so deployments need network-level egress restrictions. The robots
and sitemap probe connects directly to the IP addresses returned here.
"""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlparse

_BLOCKED_HOSTNAME_SUFFIXES = (".localhost",)
_BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",  # cloud metadata endpoints — never legitimate scan targets
}
_ALLOWED_SCHEMES = {"http", "https"}
_CLOUD_METADATA_IPS = {"168.63.129.16", "100.100.100.200"}
_IPV4_COMPATIBLE = ipaddress.ip_network("::/96")
_NAT64_WELL_KNOWN = ipaddress.ip_network("64:ff9b::/96")
_PRIVATE_IPV4 = tuple(ipaddress.ip_network(cidr) for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
_PRIVATE_IPV6 = ipaddress.ip_network("fc00::/7")


class URLValidationError(ValueError):
    """Raised for any URL that must not be scanned. `code` is machine-readable for the API layer."""

    def __init__(self, message: str, code: str):
        self.message = message
        self.code = code
        super().__init__(message)


@dataclass(frozen=True)
class ValidatedTarget:
    url: str
    hostname: str
    resolved_ips: tuple[str, ...]


def _embedded_ipv4(ip: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    if (ip in _IPV4_COMPATIBLE and int(ip) > 1) or ip in _NAT64_WELL_KNOWN:
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return None


def _address_block_code(ip_str: str) -> str | None:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return "non_public_address"
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if isinstance(ip, ipaddress.IPv6Address) and (embedded := _embedded_ipv4(ip)) is not None:
        if _address_block_code(str(embedded)) == "private_address_blocked":
            return "private_address_blocked"
        return "non_public_address"
    if (
        ip.is_loopback or ip.is_link_local or str(ip) in _CLOUD_METADATA_IPS
        or (isinstance(ip, ipaddress.IPv6Address) and (ip.is_site_local or ip in _PRIVATE_IPV6))
        or isinstance(ip, ipaddress.IPv4Address) and any(ip in network for network in _PRIVATE_IPV4)
    ):
        return "private_address_blocked"
    if not ip.is_global or ip.is_reserved or ip.is_multicast or getattr(ip, "scope_id", None) is not None:
        return "non_public_address"
    return None


def _is_blocked_ip(ip_str: str) -> bool:
    return _address_block_code(ip_str) is not None


def _resolve(hostname: str) -> tuple[str, ...]:
    try:
        addrinfo = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise URLValidationError(f"Could not resolve hostname: {hostname}", "dns_resolution_failed") from exc
    ips = tuple(dict.fromkeys(info[4][0] for info in addrinfo))
    if not ips:
        raise URLValidationError(f"Could not resolve hostname: {hostname}", "dns_resolution_failed")
    return ips


def validate_public_url(raw_url: str) -> ValidatedTarget:
    """Full validation for a user-submitted scan target. Raises URLValidationError on any failure."""
    raw_url = (raw_url or "").strip()
    if not raw_url:
        raise URLValidationError("Please provide a website URL.", "empty_url")

    try:
        parsed = urlparse(raw_url)
        hostname = parsed.hostname
        _ = parsed.port
    except ValueError as exc:
        raise URLValidationError("That doesn't look like a valid URL.", "malformed_url") from exc

    if parsed.scheme.lower() not in _ALLOWED_SCHEMES:
        raise URLValidationError("Only http and https URLs are supported.", "invalid_scheme")

    if not hostname or any(c.isspace() or c in "\\%" for c in hostname):
        raise URLValidationError("That doesn't look like a valid URL.", "malformed_url")
    if parsed.username is not None or parsed.password is not None:
        raise URLValidationError("Remove the username or password from the website URL.", "malformed_url")

    return validate_hostname(hostname, context_url=raw_url)


def validate_hostname(hostname: str, *, context_url: str) -> ValidatedTarget:
    """Resolve a hostname and require every returned address to be public."""
    lowered = hostname.lower().rstrip(".")

    if lowered in _BLOCKED_HOSTNAMES or any(lowered.endswith(s) for s in _BLOCKED_HOSTNAME_SUFFIXES):
        raise URLValidationError("Scanning local or internal hosts is not allowed.", "blocked_host")

    # A bare IP literal in the URL — validate it directly, no DNS involved.
    try:
        literal_ip = ipaddress.ip_address(lowered)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        if code := _address_block_code(str(literal_ip)):
            description = "a private or internal" if code == "private_address_blocked" else "a non-public"
            raise URLValidationError(
                f"{literal_ip} is {description} address and cannot be scanned.", code
            )
        return ValidatedTarget(url=context_url, hostname=lowered, resolved_ips=(str(literal_ip),))

    resolved_ips = _resolve(lowered)
    # Windows can synthesize DNS64 or IPv4-compatible answers alongside the matching A.
    # Ignore only a redundant alias of an independently verified public IPv4 answer.
    public_ipv4 = {ip for ip in resolved_ips if ":" not in ip and not _is_blocked_ip(ip)}
    public_ips: list[str] = []
    for ip_str in resolved_ips:
        try:
            ip = ipaddress.ip_address(ip_str)
        except ValueError:
            ip = None
        if isinstance(ip, ipaddress.IPv6Address):
            if ip.ipv4_mapped is not None:
                ip_str = str(ip.ipv4_mapped)
            elif (embedded := _embedded_ipv4(ip)) is not None and str(embedded) in public_ipv4:
                continue
        code = _address_block_code(ip_str)
        if code == "private_address_blocked":
            raise URLValidationError(
                f"'{hostname}' resolves to a private or internal address and cannot be scanned.", code
            )
        if code:
            raise URLValidationError(
                f"DNS returned a non-public address for '{hostname}'. Check the site's DNS records or network and retry.",
                "non_public_dns_answer",
            )
        public_ips.append(ip_str)

    return ValidatedTarget(url=context_url, hostname=lowered, resolved_ips=tuple(dict.fromkeys(public_ips)))


_NON_NETWORK_SCHEMES = {"data", "blob", "about"}


def validate_browser_request(url: str) -> None:
    """Validate network documents while allowing renderer-local URLs."""
    if url.partition(":")[0].lower() not in _NON_NETWORK_SCHEMES:
        validate_public_url(url)


def is_request_allowed(url: str) -> bool:
    """Lightweight boolean check for intercepted browser document URLs.

    Non-network schemes (data:/blob:/about:) carry no hostname to validate and pose no SSRF
    risk — they never leave the renderer process — so they pass through untouched. Everything
    else must be http(s) to a resolved, non-internal address.
    """
    try:
        validate_browser_request(url)
        return True
    except URLValidationError:
        return False
    except Exception:
        return False
