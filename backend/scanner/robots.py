"""Evaluate observed robots.txt rules against the audited path."""

from __future__ import annotations

import re
from urllib.parse import quote, urlsplit

_UNRESERVED = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
_PERCENT_BYTE = re.compile(r"%([0-9a-fA-F]{2})")


def _normalise(value: str) -> str:
    encoded = quote(value, safe="/?:@!$&'()*+,;=%[]")

    def decode_unreserved(match: re.Match) -> str:
        byte = chr(int(match[1], 16))
        return byte if byte in _UNRESERVED else match[0].upper()

    return _PERCENT_BYTE.sub(decode_unreserved, encoded)


def _groups(text: str) -> list[tuple[list[str], list[tuple[bool, str]]]]:
    groups: list[tuple[list[str], list[tuple[bool, str]]]] = []
    agents: list[str] = []
    rules: list[tuple[bool, str]] = []
    saw_rule = False
    for line in text.splitlines():
        field, separator, value = line.split("#", 1)[0].partition(":")
        if not separator:
            continue
        field, value = field.strip().lower(), value.strip()
        if field == "user-agent" and value:
            if saw_rule:
                groups.append((agents, rules))
                agents, rules, saw_rule = [], [], False
            agents.append(value.casefold())
        elif field in {"allow", "disallow"} and agents:
            saw_rule = True
            if value.startswith("/"):
                rules.append((field == "allow", value))
    if agents:
        groups.append((agents, rules))
    return groups


def _matches(path: str, rule: str) -> bool:
    anchored = rule.endswith("$")
    pattern = _normalise(rule[:-1] if anchored else rule)
    if "*" not in pattern:
        return path == pattern if anchored else path.startswith(pattern)

    first, *middle, last = pattern.split("*")
    if not path.startswith(first):
        return False
    bounds = len(path)
    if anchored and last:
        if not path.endswith(last):
            return False
        bounds -= len(last)
    elif last:
        middle.append(last)
    position = len(first)
    for part in middle:
        if not part:
            continue
        next_position = path.find(part, position, bounds)
        if next_position < 0:
            return False
        position = next_position + len(part)
    return position <= bounds


def policy_for_path(text: str, agent: str, url: str) -> tuple[bool, str | None]:
    """Combine matching groups and evaluate the most specific Allow/Disallow rule."""
    parsed = urlsplit(url)
    raw_path = parsed.path or "/"
    if parsed.query:
        raw_path += "?" + parsed.query
    path = _normalise(raw_path)
    groups = _groups(text)
    named = [rules for agents, rules in groups if agent.casefold() in agents]
    applicable = named if named else [rules for agents, rules in groups if "*" in agents]
    best: tuple[int, bool, str] | None = None
    for rules in applicable:
        for allowed, pattern in rules:
            if not _matches(path, pattern):
                continue
            normalized = _normalise(pattern.removesuffix("$")).replace("*", "")
            specificity = len(_PERCENT_BYTE.sub("x", normalized))
            candidate = (specificity, allowed, pattern)
            if best is None or candidate[:2] > best[:2]:
                best = candidate
    if best is None:
        return True, None
    return best[1], f"{'Allow' if best[1] else 'Disallow'}: {best[2]}"


def blocks_default_crawling(text: str) -> bool:
    rules = [rule for agents, group_rules in _groups(text) if "*" in agents for rule in group_rules]
    return any(not allowed and path in {"/", "/*"} for allowed, path in rules) and not any(
        allowed for allowed, _ in rules
    )
