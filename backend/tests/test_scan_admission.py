import asyncio

import httpx
import pytest

from main import app
from security.url_validation import ValidatedTarget
from services import scan_service
from tests.conftest import make_scan_results


@pytest.mark.asyncio
async def test_scan_capacity_is_shared_and_released_after_completion(monkeypatch):
    release = asyncio.Event()

    def validate(url: str) -> ValidatedTarget:
        return ValidatedTarget(url=url, hostname="example.test", resolved_ips=("93.184.216.34",))

    async def execute(scan_id, url, started_at, on_stage=None):
        await release.wait()
        return make_scan_results(url=url).model_copy(update={"scan_id": scan_id})

    monkeypatch.setattr(scan_service.settings, "max_pending_scan_jobs", 1)
    monkeypatch.setattr(scan_service, "_scans", {})
    monkeypatch.setattr(scan_service, "_scan_jobs", set())
    monkeypatch.setattr(scan_service, "validate_public_url", validate)
    monkeypatch.setattr(scan_service, "_execute_scan", execute)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        payload = {"url": "https://example.test/"}
        try:
            first = await client.post("/api/scans", json=payload)
            assert first.status_code == 202

            for path in ("/api/scans", "/api/website/evaluate"):
                busy = await client.post(path, json=payload)
                assert busy.status_code == 503
                assert busy.json()["detail"]["code"] == "scan_capacity_reached"
            assert len(scan_service._scans) == 1

            release.set()
            await asyncio.gather(*scan_service._scan_jobs)
            next_scan = await client.post("/api/scans", json=payload)
            assert next_scan.status_code == 202
        finally:
            release.set()
            await asyncio.gather(*scan_service._scan_jobs)
