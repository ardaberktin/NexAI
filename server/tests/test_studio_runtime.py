import asyncio
import unittest
from threading import Barrier
from unittest.mock import AsyncMock, patch

import httpx

from nex.live.dialogue import Dialogue
from nex.web_evidence import prompt_pages
from nex.web_html import Page
from nex.web_intent import WebRequest
from nex.web_search import PageReaders, diverse_pages, lookup
from nex.web_transport import WebReadError


class StudioRuntimeTests(unittest.TestCase):
    def test_long_search_batches_keep_verbatim_support_and_original_citation_ids(self):
        pages = [{"number": i, "title": f"Article {i}", "url": f"https://example.org/{i}",
                  "excerpt": "Background detail. " * 60} for i in range(1, 25)]
        fact = "The moon travels between the sun and the earth during a solar eclipse."
        pages[-1]["excerpt"] += fact
        data = prompt_pages(pages, 4300, "What causes a solar eclipse?")
        self.assertEqual(data[0]["number"], 24)
        self.assertIn(fact, data[0]["excerpt"])
        self.assertGreater(len(data[0]["excerpt"]), 300)
        for page in data:
            self.assertIn(page["excerpt"], pages[page["number"] - 1]["excerpt"])
        self.assertTrue(pages[-1]["excerpt"].endswith(fact))

    def test_parallel_search_releases_workers_for_browser_only_after_last_batch(self):
        readers = PageReaders()
        with readers.batch() as first:
            with readers.batch() as second:
                self.assertIs(first, second)
            self.assertEqual(first.submit(int, "10").result(), 10)
        with self.assertRaises(RuntimeError):
            first.submit(int, "11")
        with readers.batch() as next_batch:
            self.assertIsNot(first, next_batch)

    def test_parallel_reads_keep_citation_order_and_partial_results(self):
        pages = [Page(str(i), f"https://site{i}.org/", "snippet") for i in range(12)]
        barrier = Barrier(len(pages), timeout=4)

        def read(url):
            barrier.wait()
            if url == pages[3].url:
                raise WebReadError("blocked")
            return Page("result", url, "body")

        with patch("nex.web_search.search", return_value=pages), patch("nex.web_search.read_page", side_effect=read):
            results = lookup(WebRequest(terms="eclipse"))
        self.assertEqual([p.url for p in results], [p.url for p in pages])
        self.assertEqual(results[3], pages[3])
        self.assertIn("body", results[8].text)

    def test_ranking_diversifies_hosts_and_removes_duplicate_urls(self):
        pages = [Page("Sun", "https://example.org/"), Page("Solar eclipse", "https://example.org/news"),
                 Page("New moon", "https://other.org/")]
        self.assertEqual(diverse_pages(pages * 2, "solar eclipse"), [pages[1]])
        self.assertEqual(diverse_pages(pages * 2, "solar eclipse sun moon"), [pages[1], pages[2], pages[0]])

    def test_results_for_only_first_term_do_not_crowd_out_other_index(self):
        partial = Page("Best in class", "https://example.org/", "The best.")
        match = Page("Telescopes for beginners", "https://example.org/sky")
        self.assertEqual(diverse_pages([partial, match], "best beginner telescope"), [match])


class ModelPriorityTests(unittest.IsolatedAsyncioTestCase):
    async def test_background_prefers_excalibur_and_only_retries_failure(self):
        dialogue = Dialogue(None, "unused", "unused")
        self.addAsyncCleanup(dialogue.close)
        dialogue.complete = AsyncMock(side_effect=["local", httpx.ConnectError("offline"), "fallback"])
        self.assertEqual(await dialogue.background_text([], 6), "local")
        self.assertEqual(await dialogue.background_text([], 6), "fallback")
        self.assertEqual([call.args[0] for call in dialogue.complete.await_args_list],
                         [dialogue.local, dialogue.local, dialogue.mac])

    async def test_stream_does_not_repeat_a_partial_response(self):
        dialogue = Dialogue(None, "unused", "unused")
        self.addAsyncCleanup(dialogue.close)

        async def interrupted(client, messages, limit, emit, **kwargs):
            await emit("partial")
            raise httpx.ReadError("interrupted")

        dialogue.stream_complete = AsyncMock(side_effect=interrupted)
        emit = AsyncMock()
        await asyncio.wait_for(dialogue.stream_background([], 5, emit), 3)
        dialogue.stream_complete.assert_awaited_once()
        self.assertIs(dialogue.stream_complete.await_args.args[0], dialogue.local)
        emit.assert_awaited_once_with("partial")
