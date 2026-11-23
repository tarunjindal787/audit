from __future__ import annotations

import asyncio
import csv
from io import StringIO
from urllib.parse import urlsplit

import httpx
import pytest

from main import app
from models.scan_models import HeadingInfo
from scanner.browser import ScanBrowserError
from security.url_validation import ValidatedTarget
from services import report_export, scan_service
from services.competitor_comparison import comparison_scores
from tests.conftest import make_scan_results

WORKSPACE = {"X-Audit-Workspace": "audit-browser-one-000000000000000"}
OTHER_WORKSPACE = {"X-Audit-Workspace": "audit-browser-two-000000000000000"}


@pytest.fixture
def audit_scanner(audit_repository, monkeypatch):
    async def validate(url: str) -> ValidatedTarget:
        return ValidatedTarget(url=url, hostname=urlsplit(url).hostname, resolved_ips=("93.184.216.34",))

    async def scan(scan_id, url, started_at, on_stage=None):
        hostname = urlsplit(url).hostname
        if hostname == "blocked.example":
            raise ScanBrowserError("HTTP 403", "http_error")
        result = make_scan_results(url=url)
        result.scan_id = scan_id
        result.extracted.seo.headings = [HeadingInfo(level=1, text=f"{hostname.split('.')[0]} products")]
        return result

    monkeypatch.setattr(scan_service, "validate_url_for_api", validate)
    monkeypatch.setattr(scan_service, "_execute_scan", scan)


async def _after_job(client: httpx.AsyncClient, route: str, completed) -> dict:
    async with asyncio.timeout(8):
        while True:
            response = await client.get(route, headers=WORKSPACE)
            assert response.status_code == 200, response.text
            payload = response.json()
            if completed(payload):
                return payload
            await asyncio.sleep(0.025)


@pytest.mark.asyncio
async def test_audit_history_is_workspace_scoped_and_exports_saved_report(audit_scanner):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/audits", headers=WORKSPACE, json={"url": "https://primary.example/"})
        assert response.status_code == 202, response.text
        audit_id = response.json()["audit_id"]
        path = f"/api/audits/{audit_id}"
        report = await _after_job(client, path, lambda result: result["status"] == "completed")
        assert report["scan_id"] == report["result"]["scan_id"]
        assert report["result"]["submitted_url"] == "https://primary.example/"
        assert "workspace_hash" not in report
        assert (await client.get(path)).status_code == 401
        assert (await client.get(path, headers=OTHER_WORKSPACE)).status_code == 404

        history = await client.get("/api/history", headers=WORKSPACE)
        assert history.json()["audits"][0]["audit_id"] == audit_id
        assert "result" not in history.json()["audits"][0]
        assert (await client.get("/api/history", headers=OTHER_WORKSPACE)).json()["audits"] == []
        trends = await client.get("/api/history/trends?domain=primary.example&mode=single", headers=WORKSPACE)
        assert trends.json()["points"][0]["overall_score"] == report["overall_score"]
        downloaded = await client.get(path + "/export?format=json", headers=WORKSPACE)
        assert downloaded.status_code == 200
        assert downloaded.headers["content-disposition"].endswith('.json"')
        assert downloaded.json()["result"] == report["result"]
        csv_response = await client.get(path + "/export?format=csv", headers=WORKSPACE)
        assert csv_response.status_code == 200
        assert list(csv.DictReader(StringIO(csv_response.text)))[0]["url"] == report["target_url"]
        assert (await client.get(path + "/export?format=csv", headers=OTHER_WORKSPACE)).status_code == 404


@pytest.mark.asyncio
async def test_comparison_uses_observed_pages_and_retains_partial_failures(audit_scanner):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        for domain, expected in (("competitor.example", "completed"), ("blocked.example", "failed")):
            response = await client.post("/api/comparisons", headers=WORKSPACE, json={
                "primary_url": "https://primary.example/",
                "competitor_url": f"https://{domain}/",
                "mode": "single",
            })
            assert response.status_code == 202, response.text
            comparison_id = response.json()["comparison_id"]
            result = await _after_job(
                client, f"/api/comparisons/{comparison_id}",
                lambda value: value["primary"]["status"] == "completed" and value["competitor"]["status"] == expected,
            )
            assert result["primary_audit_id"] != result["competitor_audit_id"]
            assert len(result["metrics"]) == 4
            if expected == "completed":
                assert result["differences"]["headings"]["primary_only"] == [
                    {"value": "primary products", "urls": ["https://primary.example/"]},
                ]
                assert result["differences"]["headings"]["competitor_only"] == [
                    {"value": "competitor products", "urls": ["https://competitor.example/"]},
                ]
            else:
                assert result["competitor"]["error"]["code"] == "http_error"
                assert all(metric["delta"] is None for metric in result["metrics"])


def test_incompatible_scores_and_export_escaping():
    current = {
        "mode": "single", "status": "completed", "scoring_config_version": "2",
        "result": {"categories": {"seo": {"score": 90}}},
    }
    older = {**current, "scoring_config_version": "1"}
    assert comparison_scores(current, older)[0]["delta"] is None
    assert comparison_scores(current, current)[0]["delta"] == 0

    audit = {"mode": "single", "status": "completed", "target_url": "=<script>alert(1)</script>",
             "overall_score": None, "result": {}}
    assert report_export.csv_report(audit).splitlines()[1].split(",")[4].startswith("'=")
    html = report_export._print_html(audit)
    assert "&lt;script&gt;" in html
    assert "<script>" not in html
