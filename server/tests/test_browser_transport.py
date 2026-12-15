"""Public browser navigation, data disclosure and resource-budget checks."""

import unittest
from email.message import Message
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from nex.studio.browser_transport import PageReader, reading_url, resource
from nex.web_transport import WebReadError, public_url

ROOT = "https://example.org/"


class BrowserURLTests(unittest.TestCase):
    def test_only_public_filters_survive_and_regular_web_reads_are_unchanged(self):
        url = ROOT + "find?checkin=2026-12-21&checkout=2026-12-28&q=Lake+View&page=2"
        self.assertEqual(reading_url(url + "&token=x&unknown=y&page=3#section"), url)
        self.assertEqual(public_url(url), ROOT + "find")
        for query in ["query=name%40example.org", "q=credentials", "checkin=2026-02-29",
                      "adults=not-a-number", "q=Lake%0AView", "q=123456789"]:
            self.assertEqual(reading_url(ROOT + "?" + query), ROOT)
        for url in ["http://example.org/", "https://example.local/", ROOT + "checkout",
                    "https://user@example.org/", "https://127.0.0.1/"]:
            with self.assertRaises(WebReadError):
                reading_url(url)

    def test_document_redirects_recheck_public_destination_and_drop_unrelated_query(self):
        headers = Message()
        headers["Location"] = "/find?session=test&q=Park"
        response = Mock(status=302, headers=headers)
        connection = Mock()
        with patch("nex.studio.browser_transport.open_response", return_value=(connection, response)):
            result = resource(ROOT, "document")
            self.assertEqual(result["headers"]["Location"], ROOT + "find?q=Park")
            headers.replace_header("Location", "https://internal.local/data")
            with self.assertRaises(WebReadError):
                resource(ROOT, "document")
        self.assertEqual(connection.close.call_count, 2)
        self.assertEqual(response.close.call_count, 2)

    def test_realistic_document_size_does_not_relax_type_or_attachment_checks(self):
        headers = Message()
        headers["Content-Type"] = "text/html"
        headers["Set-Cookie"] = "unused"
        response = Mock(status=200, headers=headers)
        with (patch("nex.studio.browser_transport.open_response", return_value=(Mock(), response)),
              patch("nex.studio.browser_transport.body_bytes", return_value=b"x" * 1_100_000)):
            result = resource(ROOT, "document")
            self.assertEqual(len(result["body"]), 1_100_000)
            self.assertNotIn("Set-Cookie", result["headers"])
            with self.assertRaises(WebReadError):
                resource(ROOT, "script")
            headers["Content-Disposition"] = "attachment"
            with self.assertRaises(WebReadError):
                resource(ROOT, "document")


class BrowserRequests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.main = object()
        self.reader = PageReader(SimpleNamespace(main_frame=self.main))
        self.reader.url = ROOT

    async def request(self, kind, url, method="GET", frame=None):
        route = AsyncMock()
        route.request = SimpleNamespace(method=method, frame=frame or self.main,
                                        resource_type=kind, url=url)
        await self.reader.route(route)
        return route

    async def test_no_external_writes_frames_private_urls_or_cross_origin_data(self):
        with patch("nex.studio.browser_transport.read_resource") as read:
            for args in [("fetch", ROOT, "POST"), ("document", ROOT, "POST"), ("document", ROOT, "GET", object()),
                         ("script", "https://example.local/x"), ("xhr", "https://other.org/"),
                         ("image", ROOT + "account/"), ("websocket", ROOT)]:
                route = await self.request(*args)
                route.abort.assert_awaited_once()
                route.fulfill.assert_not_awaited()
            read.assert_not_called()

    async def test_redirect_reenters_interception_and_consumes_a_document_per_hop(self):
        destination = ROOT + "find?q=Orchard&page=2"
        hop = {"status": 302, "headers": {"Location": destination}}
        with patch("nex.studio.browser_transport.read_resource", side_effect=[hop, {"body": "<p>Park</p>"}]):
            route = await self.request("document", ROOT)
            doc = route.fulfill.await_args.kwargs
            self.assertNotIn("Location", doc["headers"])
            self.assertIn("find?q=Orchard&amp;page=2", doc["body"])
            self.assertTrue(self.reader.redirecting)
            self.assertIsNone(self.reader.url)
            await self.request("document", destination)
            self.assertFalse(self.reader.redirecting)
            self.assertEqual(self.reader.url, destination)
            self.assertEqual(self.reader.documents, 10)

    async def test_public_assets_are_cached_per_tab_and_leave_room_for_navigation(self):
        asset = "https://cdn.example.org/search.js"
        self.reader.remaining = 1
        with patch("nex.studio.browser_transport.read_resource", return_value={"body": b"script"}) as read:
            for _ in range(2):
                route = await self.request("script", asset)
                route.fulfill.assert_awaited_once()
            read.assert_called_once_with(asset, "script")
            route = await self.request("image", ROOT + "a.png")
            route.abort.assert_awaited_once()
            read.return_value = {"body": "<main>Results</main>"}
            route = await self.request("document", ROOT + "?q=Park&ref=unused")
            route.fulfill.assert_awaited_once()
            self.assertEqual(self.reader.url, ROOT + "?q=Park")
            self.assertEqual(self.reader.documents, 11)
