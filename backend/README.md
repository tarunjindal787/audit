# WebRate AI Scanner and Evaluation Backend

FastAPI runs passive website scans with Playwright and Chromium, captures desktop and mobile
screenshots, extracts page evidence, and optionally runs Lighthouse. The evaluation API scores
that evidence across 12 categories and returns recommendations. The whole-site API evaluates
multiple pages and aggregates their results. Unavailable metrics report a reason.

## Architecture

```
backend/
├── main.py                 FastAPI app, CORS, health check, static screenshot serving
├── config.py                Settings (CORS origins, timeouts, viewport sizes, feature flags)
├── api/
│   └── scan_routes.py       POST /api/scans, GET .../status, GET .../results
├── models/
│   └── scan_models.py        Pydantic request/response/result models
├── security/
│   └── url_validation.py     SSRF/DNS-rebinding defense — see "Security" below
├── scanner/
│   ├── browser.py             Playwright: navigation, screenshots, console/network capture
│   ├── page_extractor.py      BeautifulSoup: SEO/content/technical extraction from the DOM
│   ├── lighthouse.py          Shells out to the Lighthouse CLI, parses its JSON report
│   ├── screenshot.py          Screenshot file persistence
│   └── network_inspector.py   Console + failed-request listeners attached to the page
└── services/
    └── scan_service.py        Async scanner pipeline with persistent scan records
```

SQLite stores audit runs, page scans, evaluations, site reports, and comparisons.
FastAPI applies Alembic migrations at startup. The database defaults to
`storage/audits.sqlite3`, configurable through `AUDIT_DATABASE_PATH`. Interrupted jobs keep
their saved progress and can be retried. Use a persistent volume for the database and
artifact directories on container hosts. The current Render configuration requires that
volume to be configured separately.

## API endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Health check (used by Render) |
| `POST` | `/api/scans` | Validates the URL and starts a scan. `{"url": "https://example.com"}` → `{"scan_id": "...", "status": "queued"}` (202) |
| `GET` | `/api/scans/{scan_id}/status` | `{"scan_id", "status", "progress" (0-100), "current_stage", "error"}` |
| `GET` | `/api/scans/{scan_id}/results` | Full raw results once `status == "completed"`; 409 while still running, returns the error object if `status == "failed"` |
| `POST` | `/api/evaluate` | Scores a completed scan identified by `scan_id` |
| `GET` | `/api/evaluation/{evaluation_id}` | Evaluation details, with separate `/categories`, `/issues`, and `/recommendations` endpoints |
| `POST` | `/api/website/evaluate` | Evaluates up to 15 pages and returns an aggregate with page-level IDs |
| `GET` | `/api/website/evaluate/{website_evaluation_id}` | Retrieves a saved whole-site evaluation |
| `GET` | `/api/benchmark/latest` | Reads the most recent saved benchmark report |
| `POST` | `/api/audits` | Queues a single-page or crawl audit and returns its audit ID |
| `GET` | `/api/audits/{audit_id}/status` | Reads audit progress and errors |
| `GET` | `/api/audits/{audit_id}` | Reads the saved audit, including result data when available |
| `POST` | `/api/comparisons` | Queues two audits with one comparison ID |
| `GET` | `/api/comparisons/{comparison_id}` | Reads both audits and their measured differences |
| `GET` | `/api/history`, `/api/history/trends` | Lists workspace audits and domain score trends |
| `GET` | `/api/audits/{audit_id}/export?format=json\|csv\|pdf` | Downloads a stored report |

New audit, comparison, history, and export routes require the browser's
`X-Audit-Workspace` key. The API stores the key's hash. Comparison submissions reserve
two slots under the shared `MAX_PENDING_SCAN_JOBS` cap. An exhausted queue returns
`503 scan_capacity_reached`.

### Example: a completed scan's results (abridged)

```json
{
  "scan_id": "9f251f9f407e42b6",
  "status": "completed",
  "results": {
    "submitted_url": "https://example.com",
    "extracted": {
      "basic": { "title": "Example Domain", "final_url": "https://example.com/", "html_size_bytes": 2373 },
      "seo": { "heading_counts": { "h1": 0 }, "images_total": 0, "internal_links": 0, "external_links": 1 },
      "content": { "word_count": 91 },
      "technical": { "https": true, "status_code": 200, "was_redirected": false, "failed_requests": [] }
    },
    "screenshots": {
      "desktop": { "available": true, "url": "/static/screenshots/9f251f9f-desktop.png", "width": 1440, "height": 900 },
      "mobile":  { "available": true, "url": "/static/screenshots/9f251f9f-mobile.png", "width": 390, "height": 844 }
    },
    "lighthouse": {
      "desktop": { "available": true, "scores": { "performance": { "value": 100 }, "accessibility": { "value": 96 }, "seo": { "value": 80 }, "best_practices": { "value": 100 } } },
      "mobile":  { "available": true, "scores": { "performance": { "value": 100 }, "accessibility": { "value": 96 }, "seo": { "value": 80 }, "best_practices": { "value": 100 } } }
    }
  }
}
```

## Running it locally

```bash
cd backend
python -m venv venv
source venv/Scripts/activate      # Windows Git Bash; use `venv\Scripts\activate.bat` for cmd.exe
pip install -r requirements.txt
python -m playwright install chromium

cp .env.example .env
# Edit .env: set LIGHTHOUSE_CHROME_PATH to the path `python -c "from playwright.sync_api import sync_playwright;
# p = sync_playwright().start(); print(p.chromium.executable_path)"` prints, so Lighthouse reuses
# the same browser instead of trying to find or download its own.

uvicorn main:app --port 8787
```

Lighthouse also needs Node.js + `npx` on PATH (it's invoked as a subprocess) — if neither is
found, Lighthouse results come back `available: false, reason: "lighthouse_cli_not_found"`
rather than the scan failing outright; everything else still works.

Copy the root `.env.local.example` to `.env.local` to point the frontend at
`http://127.0.0.1:8787`. Update `NEXT_PUBLIC_API_URL` if you use another port.

On Windows, the command above uses the event loop Playwright needs to start its browser
process. Uvicorn's `--reload` mode selects an event loop that cannot launch it. Restart the
backend after code changes.

## Deployment (Render or any container host)

```bash
docker build -t webrate-ai-scanner ./backend
docker run -p 8000:8000 webrate-ai-scanner
```

`render.yaml` is set up for Render's Docker-based web service (`env: docker`). Before deploying:

1. **CORS** — `config.py`'s `cors_allow_origins`/`cors_allow_origin_regex` are hardcoded to the
   known frontend origins (`http://localhost:3000`, `https://siteplus-three.vercel.app`, and
   Vercel preview URLs matching `siteplus-*.vercel.app`). Update these if the frontend's
   deployed URL changes.
2. **Frontend env var** — once deployed, set `NEXT_PUBLIC_API_URL` to the Render service's
   public URL in Vercel's project settings (Production and/or Preview environment).
3. The Dockerfile is prepared and documented but **not build-tested in this environment**
   (no Docker available here) — verify the build once on a machine or CI that has it before
   relying on it for a real deploy. See "Known limitations" below.

## Scanner network controls

- Submitted URLs must use HTTP(S). The validator checks DNS answers and rejects
  non-public addresses. A redundant synthetic IPv6 answer using the well-known NAT64 prefix or
  the IPv4-compatible prefix is discarded only when its matching, independently returned IPv4
  address is public. Chromium also validates intercepted document requests, including redirects.
- The robots and sitemap probe stays on the final page's origin, validates each request and
  redirect, and connects to a validated IP while preserving the HTTP host and TLS identity.
  Response reads, redirects, and request time are bounded.
- `DNS_RESOLUTION_TIMEOUT_S` defaults to 8 seconds. `NAVIGATION_TIMEOUT_MS` defaults to 45,000 ms
  for the main response and DOM readiness. Slow images and other background resources are outside
  that readiness requirement. Full-load timing is reported when Chromium observed the load event.
- `SCREENSHOT_TIMEOUT_MS` defaults to 6,000 ms per capture. `BROWSER_DIAGNOSTIC_TIMEOUT_S` defaults to
  6 seconds per optional diagnostic and `MOBILE_CAPTURE_TIMEOUT_S` defaults to 35 seconds. If a
  diagnostic cannot finish, the audit keeps the HTML and the evidence it collected.
- `SCAN_TIMEOUT_S` defaults to 150 seconds for each page's browser capture. If the main document
  was already validated, available evidence is saved even when capture reaches this limit.
  Site metadata probes and optional Lighthouse use their own limits.
- `CRAWL_TIMEOUT_S` defaults to 240 seconds for the homepage and discovered pages. The report
  retains completed pages and flags timed-out coverage. If the homepage cannot be audited, the
  crawl returns a failure with the homepage error. These settings can be set in the backend environment.

Chromium resolves its own connections and can load subresources outside the intercepted document
checks. Lighthouse validates its starting URL and then launches a
separate browser. Deploy browser workers
with network-level outbound restrictions to block connections to private infrastructure.

## Tests performed (manual, against this running instance)

| Case | Target | Result |
|---|---|---|
| Normal public site | `https://example.com` | ✅ Full extraction, both screenshots, both Lighthouse runs (Performance 100, Accessibility 96, SEO 80, Best Practices 100) |
| Redirects | `http://github.com` | ✅ `was_redirected: true`, `redirect_chain` and `final_url` correctly captured |
| Slow loading | `https://httpbin.org/delay/3` | ✅ Completes normally within the navigation timeout |
| Invalid URL | `""`, `"not a url"`, `"ftp://example.com"` | ✅ Rejected with 422/400 and a specific reason each |
| Unresolvable domain | `http://this-domain-does-not-exist-xyz123.invalid` | ✅ 400 `dns_resolution_failed` |
| localhost | `http://localhost:8787` | ✅ 400 `blocked_host` |
| Private/internal IPs | `127.0.0.1`, `169.254.169.254` (cloud metadata), `10.0.0.1`, `192.168.1.1`, `::1` | ✅ All 400 `private_address_blocked` |
| Fails to load | `https://expired.badssl.com` (expired cert) | ✅ `status: "failed"`, meaningful error (`net::ERR_CERT_DATE_INVALID`), no fake score |
| Status/results lifecycle | — | ✅ `/results` returns 409 while running, 404 for an unknown scan_id, the error object for a failed scan |

Not yet exercised: a target whose Lighthouse run specifically fails while the browser scan
succeeds (the degrade-gracefully code path exists and was exercised indirectly while fixing a
real Windows `npx` resolution bug and a Lighthouse desktop-preset bug during development, but
wasn't separately tested against a live site that reliably fails only Lighthouse).

## Optional: LLM-assisted SEO judgment

`services/llm_seo_agent.py` adds a qualitative layer on top of the rule-based SEO analyzer —
whether the title/meta description actually read as compelling and specific (not just the right
length), whether the visible content substantively covers what the title/headings promise, and
what closely-related topics seem to be missing. It's strictly additive: the rule-based SEO
checks keep working exactly as before with or without this enabled, and the two never contradict
each other since the agent only adds new `llm:*` checks alongside them.

Disabled by default. To enable:

```bash
pip install -r requirements-llm.txt   # adds the openai package on top of requirements.txt
# set OPENAI_API_KEY in .env or the environment
```

With no key set, these checks report `available: false` with zero network calls — the same
"degrade honestly, never fabricate" pattern as every other optional capability here. Every
judgment is grounded in real evidence handed to the model (title, meta description, headings, an
excerpt of the page's visible text) and tagged at a lower confidence tier
(`evidence_source: "llm_assessment"`, always `verification_status: "needs_review"`) than the
deterministic rule-based checks — see `services/confidence_engine.py`'s source-confidence table.

## Known limitations

- **SQLite deployment.** Run a single scanner worker against the persistent data volume.
  The browser job queue keeps its existing per-process limits.
- **Lighthouse is disabled by default in `config.py`** (`lighthouse_enabled`/
  `lighthouse_mobile_enabled`) — confirmed live on Render's free tier (512MB RAM, shared with
  the Python/uvicorn process) that Lighthouse's own separately-launched Chrome process reliably
  OOM-restarts the whole container mid-scan, even after both fixing `LIGHTHOUSE_CHROME_PATH`
  resolution (see the Dockerfile's `entrypoint.sh`) and trimming Chrome's launch flags for
  memory. Screenshots, console/network capture, and SEO/content extraction are unaffected and
  work reliably on the free tier — only Lighthouse needs more headroom. Set `LIGHTHOUSE_ENABLED`
  and `LIGHTHOUSE_MOBILE_ENABLED` to `true` on a plan with more memory (Render's `starter` tier
  or above) to turn it back on.
- **Lighthouse requires Node.js in the runtime environment** — this is the one place the
  backend needs both language runtimes; the Dockerfile installs Node explicitly for this
  reason. A plain `pip install`-only deployment (no Docker, no Node) will run the browser scan
  fine but Lighthouse will come back `unavailable`.
- **Capacity is per worker.** `MAX_CONCURRENT_SCANS` limits active page scans and
  `MAX_PENDING_SCAN_JOBS` limits the combined active and waiting scan jobs. Public deployments
  can add per-caller rate limiting at the ingress.
- **Main-document response size is capped, but total page weight (all subresources) isn't** —
  a page with huge subresources could still take a while to fully load within the navigation
  timeout.
