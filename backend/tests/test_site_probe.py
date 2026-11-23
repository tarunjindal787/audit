from __future__ import annotations

from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import httpx

from scanner.lighthouse import run_lighthouse
from scanner.site_probe import probe_robots_and_sitemap
from security.url_validation import URLValidationError, ValidatedTarget, validate_public_url

_SITE = "https://example.com/"
_PINNED_IP = "192.0.2.10"


class _Chunks(httpx.AsyncByteStream):
    def __init__(self, *chunks: bytes):
        self.chunks = chunks
        self.read_count = 0

    async def __aiter__(self):
        for chunk in self.chunks:
            self.read_count += 1
            yield chunk


class SiteProbeTests(IsolatedAsyncioTestCase):
    async def _probe(self, handler, *, final_url: str = _SITE, **options):
        client_type = httpx.AsyncClient
        transport = httpx.MockTransport(handler)
        with (
            patch(
                "scanner.site_probe.httpx.AsyncClient",
                side_effect=lambda **kwargs: client_type(transport=transport, **kwargs),
            ),
            patch(
                "scanner.site_probe.validate_public_url",
                return_value=ValidatedTarget(_SITE, "example.com", (_PINNED_IP,)),
            ),
        ):
            return await probe_robots_and_sitemap(final_url, **options)

    async def test_same_origin_redirect_uses_the_validated_address_and_original_authority(self):
        paths = []

        def respond(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.url.host, _PINNED_IP)
            self.assertEqual(request.headers["host"], "example.com")
            self.assertEqual(request.extensions["sni_hostname"], "example.com")
            paths.append(request.url.path)
            if request.url.path == "/robots.txt":
                return httpx.Response(302, headers={"location": "/public/robots.txt"})
            if request.url.path == "/public/robots.txt":
                return httpx.Response(200, stream=_Chunks(b"Sitemap: site.xml\n"))
            return httpx.Response(200, stream=_Chunks(
                b"<urlset><url><loc>https://example.com/products</loc></url></urlset>"
            ))

        result = await self._probe(respond)

        self.assertEqual(paths, ["/robots.txt", "/public/robots.txt", "/public/site.xml"])
        self.assertTrue(result.robots_txt_present)
        self.assertTrue(result.sitemap_declared_in_robots)
        self.assertEqual(result.sitemap_urls, [_SITE + "products"])

    async def test_off_origin_sitemap_declaration_uses_local_fallback(self):
        paths = []

        def respond(request: httpx.Request) -> httpx.Response:
            paths.append(request.url.path)
            if request.url.path == "/robots.txt":
                return httpx.Response(
                    200, stream=_Chunks(b"Sitemap: https://static.example.com/maps/site.xml\n")
                )
            return httpx.Response(404)

        result = await self._probe(respond)

        self.assertEqual(paths, ["/robots.txt", "/sitemap.xml"])
        self.assertTrue(result.sitemap_declared_in_robots)
        self.assertEqual(result.sitemap_xml_status, 404)

    async def test_redirects_outside_the_scanned_origin_are_not_followed(self):
        paths = []

        def respond(request: httpx.Request) -> httpx.Response:
            paths.append(request.url.path)
            if request.url.path == "/robots.txt":
                return httpx.Response(404)
            return httpx.Response(302, headers={"location": "https://static.example.com/maps/site.xml"})

        result = await self._probe(respond)

        self.assertEqual(paths, ["/robots.txt", "/sitemap.xml"])
        self.assertIsNone(result.sitemap_xml_status)
        self.assertEqual(result.sitemap_urls, [])

    async def test_reads_only_a_bounded_sitemap_prefix(self):
        stream = _Chunks(
            b"<urlset><url><loc>https://example.com/first</loc></url>" + (b" " * 500_000),
            b"<url><loc>https://example.com/second</loc></url></urlset>",
        )

        def respond(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/robots.txt":
                return httpx.Response(404)
            return httpx.Response(200, stream=stream)

        result = await self._probe(respond)

        self.assertEqual(stream.read_count, 1)
        self.assertEqual(result.sitemap_urls, [_SITE + "first"])

    async def test_local_benchmark_fixture_keeps_its_configured_port(self):
        authorities = []

        def respond(request: httpx.Request) -> httpx.Response:
            authorities.append(request.headers["host"])
            return httpx.Response(404)

        result = await self._probe(
            respond, final_url="http://127.0.0.1:8399/", allow_loopback_for_benchmark=True
        )

        self.assertEqual(authorities, ["127.0.0.1:8399", "127.0.0.1:8399"])
        self.assertTrue(result.available)

    async def test_sitemap_index_and_llms_share_the_bounded_origin_probe(self):
        paths = []

        def respond(request: httpx.Request) -> httpx.Response:
            paths.append(request.url.path)
            documents = {
                "/robots.txt": b"User-agent: OAI-SearchBot\nAllow: /\n",
                "/llms.txt": b"# Example Website\n",
                "/sitemap.xml": (
                    b"<sitemapindex><sitemap><loc>https://example.com/pages.xml</loc></sitemap>"
                    b"<sitemap><loc>https://third-party.test/maps.xml</loc></sitemap></sitemapindex>"
                ),
                "/pages.xml": b"<urlset><url><loc>https://example.com/item?a=1&amp;b=2</loc></url></urlset>",
            }
            return httpx.Response(200, stream=_Chunks(documents[request.url.path]))

        result = await self._probe(respond, include_llms=True)
        self.assertEqual(set(paths), {"/robots.txt", "/llms.txt", "/sitemap.xml", "/pages.xml"})
        self.assertEqual(result.sitemap_urls, ["https://example.com/item?a=1&b=2"])
        self.assertEqual(result.llms_txt_status, 200)
        self.assertEqual(result.llms_txt, "# Example Website\n")

    def test_public_validation_rejects_shared_address_space(self):
        with self.assertRaises(URLValidationError) as context:
            validate_public_url("https://100.64.0.1/")

        self.assertEqual(context.exception.code, "non_public_address")

    async def test_lighthouse_rejects_an_unavailable_target_before_launch(self):
        with (
            patch("scanner.lighthouse.settings.lighthouse_enabled", True),
            patch("scanner.lighthouse._resolve_npx", return_value="npx"),
            patch(
                "scanner.lighthouse.validate_public_url",
                side_effect=URLValidationError("Hostname unavailable", "dns_resolution_failed"),
            ),
            patch("scanner.lighthouse.asyncio.create_subprocess_exec") as launch,
        ):
            result = await run_lighthouse(_SITE)

        launch.assert_not_called()
        self.assertFalse(result.available)
        self.assertEqual(result.reason, "lighthouse_target_unavailable")
