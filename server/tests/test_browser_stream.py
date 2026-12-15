"""Exercise takeover, stale decisions and live page observations without a network or user data."""

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from nex.studio import browser
from nex.studio.activity import Activity
from nex.studio.browser_dom import apply_gesture, observation, perform
from nex.studio.browser_transport import PageReader

URL = "https://example.org/search"


def interactive():
    task = Activity("browser")
    task.update(interactive=True, phase="thinking", frame="AAAA")
    return task


class ControlTests(unittest.TestCase):
    def test_only_owner_can_type_renew_or_return_control(self):
        task = interactive()
        task.command("phone", {"action": "take"})
        self.assertEqual(task.snapshot("mac")["phase"], "paused")
        for action in ("resume", "take", "stop", "type", "enter"):
            with self.assertRaises(ValueError):
                task.command("mac", {"action": action, "text": "Park"})
        task.command("phone", {"action": "type", "text": "公園"})
        task.command("phone", {"action": "enter"})
        self.assertTrue(task.command("phone", {"action": "renew"})["ok"])
        task.command("phone", {"action": "resume"})
        self.assertEqual(task.next_input(), ("type", "公園"))
        self.assertEqual(task.next_input(), ("enter",))
        self.assertIsNone(task.next_input())
        self.assertIsNone(task.owner)
        self.assertFalse(task.command("phone", {"action": "renew"})["ok"])
        self.assertFalse(task.accept_decision(0))
        self.assertTrue(task.accept_decision(1))

    def test_delayed_gestures_and_expired_leases_do_not_reacquire(self):
        task = interactive()
        task.command("mac", {"action": "take"})
        task.command("mac", {"action": "type", "text": "Cafe"})
        task.update(input_error="Error")
        self.assertNotIn("input_error", task.snapshot("phone"))
        task.until = 0
        self.assertFalse(task.command("mac", {"action": "renew"})["ok"])
        self.assertIsNone(task.next_input())
        with self.assertRaises(ValueError):
            task.command("mac", {"action": "enter"})
        task.command("phone", {"action": "take"})
        for value in (None, " ", 1, "a" * 201, "a\nb", "password", "me@example.org"):
            with self.assertRaises(ValueError):
                task.command("phone", {"action": "type", "text": value})
        self.assertFalse(task.inputs)


class BrowserTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.task = interactive()
        self.page = AsyncMock(url=URL)
        self.reader = PageReader(self.page)
        self.pages = []
        self.page.evaluate.return_value = {"title": "Results", "text": "Some text", "items": []}

    async def test_takeover_during_inference_invalidates_decision_and_reads_updated_page(self):
        initial = {"title": "Initial", "text": "Bookshop", "items": []}
        changed = {"title": "New page", "text": "Library", "items": []}
        self.page.evaluate.side_effect = [initial, changed]
        self.page.screenshot.return_value = b"frame"
        seen = []

        async def decide(state):
            seen.append((state["text"], state["resumed"]))
            if not state["resumed"]:
                self.task.command("mac", {"action": "scroll", "delta": 0.5})
                self.task.command("mac", {"action": "resume"})
                for _ in range(20):
                    if self.task.owner is None:
                        break
                    await asyncio.sleep(0)
                self.assertIsNone(self.task.owner)
                return {"action": "open", "url": "https://example.org/stale"}
            return {"action": "finish"}

        await self.interact(decide)
        self.assertEqual(seen, [("Bookshop", False), ("Library", True)])
        self.page.goto.assert_not_called()
        self.page.mouse.wheel.assert_awaited_once_with(0, 250)
        self.assertTrue(self.task.fields["finished"])

    async def test_timeout_during_takeover_discards_previous_page(self):
        async def decide(state):
            self.task.command("phone", {"action": "take"})
            await asyncio.Future()

        with self.assertRaises(TimeoutError):
            async with asyncio.timeout(0.15):
                await self.interact(decide)
        self.assertEqual(self.task.owner, "phone")
        self.assertEqual(self.pages, [])

    async def test_stop_cancels_pending_model_without_issuing_another_action(self):
        cancelled = asyncio.Event()

        async def decide(state):
            self.task.command("phone", {"action": "stop"})
            try:
                await asyncio.Future()
            finally:
                cancelled.set()

        await self.interact(decide)
        self.assertTrue(cancelled.is_set())
        self.assertTrue(self.task.stopped)
        self.assertFalse(self.task.accept_decision(0))
        with self.assertRaises(ValueError):
            self.task.command("phone", {"action": "take"})

    async def interact(self, decide):
        self.page.screenshot.return_value = b"frame"
        sleep = asyncio.sleep
        with patch.object(browser.asyncio, "sleep", new=lambda _: sleep(0)):
            async with asyncio.timeout(2):
                await browser.interact(self.page, self.reader, self.task, decide, self.pages, OSError)

    async def test_source_cards_bound_to_exact_document_and_link_targets_revalidated(self):
        self.reader.url = URL
        card = {"url": URL + "/1", "text": "Hotel", "context": "Central"}
        self.reader.links = [card]
        link = {"id": 1, "kind": "link", "url": URL + "/2", "label": "Tour", "context": "Seven days"}
        self.page.evaluate.side_effect = lambda *args: {"title": "T", "text": "A", "items": [link]}
        state = await observation(self.page, self.reader)
        self.assertEqual(state["links"][0], card)
        self.assertEqual(state["links"][1]["context"], "Seven days")
        element = AsyncMock()
        element.evaluate.return_value = link | {"url": URL + "/3"}
        self.page.locator = Mock()
        self.page.locator.return_value.nth.return_value.element_handle = AsyncMock(return_value=element)
        result = await perform(self.page, {"action": "click", "id": 1}, state, active=lambda: True)
        self.assertEqual(result, "control_changed")
        self.page.goto.assert_not_called()
        self.page.url = URL + "?page=2"
        self.assertNotIn(card, (await observation(self.page, self.reader))["links"])

    async def test_takeover_during_fill_prevents_search_submission(self):
        control = {"id": 1, "kind": "search", "label": "Park"}
        element = AsyncMock()
        element.evaluate.return_value = control
        element.fill.side_effect = lambda *args, **kwargs: self.task.command("mac", {"action": "take"})
        self.page.locator = Mock()
        self.page.locator.return_value.nth.return_value.element_handle = AsyncMock(return_value=element)
        state = {"url": URL, "controls": [control]}
        action = {"action": "search", "text": "Lake", "id": 1}
        outcome = await perform(self.page, action, state, active=lambda: self.task.epoch == 0)
        self.assertEqual(outcome, "interrupted")
        element.press.assert_not_awaited()

    async def test_no_typing_or_enter_on_non_search_fields(self):
        field = AsyncMock()
        field.evaluate.return_value = None
        self.page.query_selector.return_value = field
        self.assertIsNotNone(await apply_gesture(self.page, ("type", "Park")))
        self.assertIsNotNone(await apply_gesture(self.page, ("enter",)))
        field.fill.assert_not_awaited()
        field.press.assert_not_awaited()
        field.evaluate.return_value = {"kind": "search"}
        await apply_gesture(self.page, ("type", "Park"))
        await apply_gesture(self.page, ("enter",))
        field.fill.assert_awaited_once_with("Park", timeout=2500)
        field.press.assert_awaited_once_with("Enter", timeout=2500)

    async def test_no_inference_when_browser_is_unavailable(self):
        with patch.object(browser, "studio_assets") as assets:
            assets.return_value.__truediv__.return_value.glob.return_value = iter(())
            result = await browser.explore(SimpleNamespace(), URL, AsyncMock())
        self.assertEqual(result, {"status": "unavailable", "pages": []})
