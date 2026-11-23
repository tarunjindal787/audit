"""Generate inert fix text from an observed finding and its captured page evidence."""

from __future__ import annotations

import json
from html import escape
from urllib.parse import urlsplit

from models.evaluation_models import CategoryResult, FixArtifact, Issue, Recommendation
from models.scan_models import ScanResults

_TITLE_CHECKS = {"title_present", "title_length"}
_DESCRIPTION_CHECKS = {"meta_description_present", "meta_description_length"}
_SCHEMA_CHECKS = {"structured_data_present", "geo_json_ld", "geo_schema_types"}


def _first_sentence(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[: limit + 1].rsplit(" ", 1)[0][:limit].rstrip(" ,;:")


def _web_url(url: str) -> str | None:
    if any(character.isspace() or ord(character) < 32 for character in url):
        return None
    try:
        parsed = urlsplit(url)
        if parsed.scheme in {"http", "https"} and parsed.hostname and parsed.username is None:
            return parsed._replace(fragment="").geturl().replace("<", "%3C").replace(">", "%3E")
    except ValueError:
        return None
    return None


def _text(value: str) -> str:
    return " ".join(value.split())


def _markdown_label(value: str) -> str:
    return "".join("\\" + c if c in r"\`*_{}[]()#+-.!<>" else c for c in _text(value))


def _snippet(language: str, content: str, placement: str, *, needs_input: bool = False) -> FixArtifact:
    return FixArtifact(
        kind="snippet", language=language, content=content, placement=placement, needs_input=needs_input
    )


def checklist(url: str, *steps: str) -> FixArtifact:
    return FixArtifact(
        kind="checklist", language="text", placement=url,
        content="\n".join(f"{index}. {step}" for index, step in enumerate(steps, 1)),
    )


def _json_ld(scan: ScanResults, target: str | None, *, choose_type: bool) -> FixArtifact:
    basic = scan.extracted.basic if scan.extracted else None
    name = _text(basic.title or "") if basic else ""
    payload = {
        "@context": "https://schema.org",
        "@type": "{{VERIFIED_SCHEMA_TYPE}}" if choose_type else "WebPage",
        "url": target or "{{CANONICAL_PAGE_URL}}",
        "name": name or "{{VERIFIED_PAGE_NAME}}",
    }
    if basic and basic.meta_description:
        payload["description"] = _text(basic.meta_description)
    body = json.dumps(payload, indent=2, ensure_ascii=False).replace("<", "\\u003c")
    return _snippet("html", f'<script type="application/ld+json">\n{body}\n</script>', "Page <head>", needs_input=True)


def fix_for_recommendation(recommendation: Recommendation, scan: ScanResults) -> FixArtifact:
    check = recommendation.check_id or ""
    target = _web_url(recommendation.affected_url) or _web_url(scan.submitted_url)
    extracted = scan.extracted
    basic = extracted.basic if extracted else None
    seo = extracted.seo if extracted else None
    h1 = next((heading.text for heading in seo.headings if heading.level == 1 and heading.text.strip()), "") if seo else ""

    if check in _TITLE_CHECKS:
        current_title = basic.title or "" if basic else ""
        title = _first_sentence(h1 or current_title, 70)
        verified = 10 <= len(title) <= 70
        return _snippet("html", f"<title>{escape(title if verified else '{{PAGE_TITLE}}')}</title>", "Page <head>", needs_input=not verified)
    if check in _DESCRIPTION_CHECKS:
        current = basic.meta_description or "" if basic else ""
        excerpt = extracted.content.content_excerpt if extracted else ""
        description = _first_sentence(current if len(current) >= 50 else excerpt, 160)
        verified = 50 <= len(description) <= 160
        value = escape(description if verified else "{{PAGE_DESCRIPTION}}", quote=True)
        return _snippet(
            "html", f'<meta name="description" content="{value}">', "Page <head>", needs_input=True
        )
    if check == "canonical_present":
        url = escape(target or "{{CANONICAL_PAGE_URL}}", quote=True)
        return _snippet("html", f'<link rel="canonical" href="{url}">', "Page <head>", needs_input=True)
    if check in _SCHEMA_CHECKS:
        return _json_ld(scan, target, choose_type=check == "geo_schema_types")
    if check in {"robots_txt_present", "sitemap_present"}:
        metadata = scan.audit_extras.robots_sitemap if scan.audit_extras else None
        sitemap = _web_url(metadata.sitemap_url) if metadata and metadata.sitemap_xml_present and metadata.sitemap_url else None
        return _snippet(
            "text",
            f"Sitemap: {sitemap or '{{PUBLIC_SITEMAP_URL}}'}",
            "Add or update the Sitemap line in /robots.txt. Keep the site's existing crawler rules.",
            needs_input=sitemap is None,
        )
    if check.startswith("geo_search_access:"):
        allowed_agents = {"OAI-SearchBot", "Claude-SearchBot", "PerplexityBot"}
        agent = check.split(":", 1)[1]
        if agent in allowed_agents:
            parsed = urlsplit(target) if target else None
            path = parsed.path or "/" if parsed else "{{PUBLIC_PATH}}"
            if parsed and parsed.query:
                path += "?" + parsed.query
            path = path.replace("*", "%2A").replace("$", "%24").replace("#", "%23")
            return _snippet(
                "text",
                f"User-agent: {agent}\nAllow: {path}$",
                "Merge this into the existing crawler group in /robots.txt if you want this page discoverable.",
                needs_input=True,
            )
    if check == "geo_llms_txt":
        site_name = seo.open_graph.get("og:site_name", "") if seo else ""
        page_title = basic.title or h1 if basic else h1
        title = _markdown_label(page_title) if page_title else "{{PAGE_TITLE}}"
        file = (
            f"# {_markdown_label(site_name) if site_name else '{{SITE_NAME}}'}\n\n"
            f"## Audited pages\n\n- [{title}](<{target or '{{PAGE_URL}}'}>)"
        )
        return _snippet("markdown", file, "Publish as /llms.txt and review the included page list.", needs_input=True)

    return checklist(recommendation.affected_url, *(recommendation.how_to_fix or [recommendation.what_to_fix]))


def add_category_fixes(result: CategoryResult, scan: ScanResults) -> CategoryResult:
    recommendations = [
        recommendation.model_copy(update={"fix": fix_for_recommendation(recommendation, scan)})
        for recommendation in result.recommendations
    ]
    fixes = {recommendation.issue_id: recommendation.fix for recommendation in recommendations}
    issues: list[Issue] = [
        issue.model_copy(update={"fix": fixes.get(issue.issue_id) or checklist(issue.affected_url, issue.recommendation)})
        for issue in result.issues
    ]
    return result.model_copy(update={"recommendations": recommendations, "issues": issues})
