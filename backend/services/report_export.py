from __future__ import annotations

import asyncio
import csv
import json
from html import escape
from io import StringIO

from playwright.async_api import async_playwright

_PDF_SLOT = asyncio.Semaphore(1)
_COLUMNS = ("section", "finding", "status", "score", "url", "evidence", "recommendation", "fix")


def _row(section: str, finding: str, **fields) -> dict:
    return {"section": section, "finding": finding, **fields}


def _finding(section: str, issue: dict, fix: dict | None = None) -> dict:
    return _row(
        section,
        issue.get("title", ""),
        status=issue.get("severity", "failed"),
        url=issue.get("affected_url", ""),
        evidence=issue.get("evidence"),
        recommendation=issue.get("recommendation"),
        fix=(fix or issue.get("fix") or {}).get("content"),
    )


def _report_rows(audit: dict) -> list[dict]:
    result = audit["result"]
    target = audit["target_url"]
    rows = [
        _row("Audit", "Overall score", status=audit["status"], score=audit.get("overall_score"), url=target),
    ]
    for category, details in result.get("categories", {}).items():
        rows.append(_row(category, "Category score", score=details.get("score"), url=target))
        fixes = {item["issue_id"]: item.get("fix") for item in details.get("recommendations", [])}
        rows.extend(_finding(category, item, fixes.get(item["issue_id"])) for item in details.get("issues", []))
        rows.extend(
            _row(category, check["label"], status="unavailable", url=target, evidence=check.get("detail"))
            for check in details.get("checks", []) if check["status"] == "unavailable"
        )
    for category, score in result.get("category_scores", {}).items():
        rows.append(_row(category, "Site score", score=score, url=target))
    for page in result.get("pages", []):
        rows.append(_row(
            "Crawl", "Page result", status=page["status"], score=page.get("overall_score"),
            url=page["url"], evidence=page.get("error"),
        ))
    for issue in result.get("sitewide_issues", []):
        rows.append(_row(
            "Site-wide", issue["title"], status=issue["severity"], url=", ".join(issue["affected_pages"]),
            evidence=issue.get("evidence") or {"occurrences": issue["occurrence_count"]},
            recommendation=issue.get("recommendation"), fix=(issue.get("fix") or {}).get("content"),
        ))
    rows.extend(_finding("Crawl", item["issue"], item.get("fix") or item["issue"].get("fix"))
                for item in result.get("page_specific_issues", []))
    geo = result.get("geo")
    if geo is not None:
        rows.append(_row("GEO", "Readiness score", score=geo.get("score"), url=target))
        fixes = {item["issue_id"]: item.get("fix") for item in geo.get("recommendations", [])}
        rows.extend(_finding("GEO", item, fixes.get(item["issue_id"])) for item in geo.get("issues", []))
        rows.extend(
            _row("GEO", check["label"], status=check["status"], url=target, evidence=check.get("detail"))
            for check in geo.get("checks", [])
        )
    return rows


def _display(value: object, *, empty: str = "") -> str:
    if value is None:
        return empty
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def csv_report(audit: dict) -> str:
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(_COLUMNS)
    for row in _report_rows(audit):
        values = [_display(row.get(column), empty="Unscored" if column == "score" and column in row else "")
                  for column in _COLUMNS]
        writer.writerow([
            "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r"))
            else value for value in values
        ])
    return output.getvalue()


def _print_html(audit: dict) -> str:
    result = audit["result"]
    title = escape(audit["target_url"])
    mode = "Site crawl" if audit["mode"] == "crawl" else "Single page"
    completed = escape(_display(audit.get("completed_at"), empty="Unavailable"))
    overall = escape(_display(audit.get("overall_score"), empty="Unscored"))
    geo = escape(_display(audit.get("geo_score"), empty="Unscored"))
    coverage = ""
    if audit["mode"] == "crawl":
        audited = result.get("pages_audited") if result.get("pages_audited") is not None else result.get("pages_scanned")
        coverage = f"<p>{escape(_display(audited))} pages audited out of {escape(_display(result.get('max_pages')))} allowed.</p>"
    cells = []
    for row in _report_rows(audit):
        cells.append("<tr>" + "".join(
            "<td>" + escape(_display(row.get(column), empty="Unscored" if column == "score" and column in row else "")[:500]) + "</td>"
            for column in ("section", "finding", "status", "score", "url", "evidence", "recommendation")
        ) + "</tr>")
    body = "".join(cells)
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><title>WebRate AI Audit</title>
<style>
@page {{ size: A4; margin: 16mm; }}
body {{ color: #182128; font: 11px Arial, sans-serif; }}
h1 {{ font-size: 24px; margin: 0 0 12px; }}
p, td {{ overflow-wrap: anywhere; }}
table {{ border-collapse: collapse; width: 100%; table-layout: fixed; }}
th, td {{ text-align: left; border: 1px solid #d7dfe3; padding: 5px; vertical-align: top; }}
th {{ background: #eef3f5; }}
tr {{ break-inside: avoid; }}
</style>
<h1>WebRate AI Audit</h1>
<p>{title}</p><p>{mode} · {completed}</p>
<p>Overall score {overall} · GEO readiness {geo}</p>{coverage}
<table><thead><tr><th>Section</th><th>Finding</th><th>Status</th><th>Score</th><th>URL</th><th>Evidence</th><th>Recommendation</th></tr></thead>
<tbody>{body}</tbody></table></html>"""


async def pdf_report(audit: dict) -> bytes:
    async def block_request(route):
        await route.abort()

    async with _PDF_SLOT, async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True, timeout=15000)
        try:
            page = await browser.new_page(java_script_enabled=False, service_workers="block")
            await page.route("**/*", block_request)
            await page.set_content(_print_html(audit), wait_until="load", timeout=10000)
            return await page.pdf(print_background=True, prefer_css_page_size=True)
        finally:
            await browser.close()
