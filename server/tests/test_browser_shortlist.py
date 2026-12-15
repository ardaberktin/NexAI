"""Browser observations must produce usable, independently checked individual options."""

import json
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from nex.conversation.plan import Plan
from nex.conversation.reply import run
from nex.conversation.sync import make_turn
from nex.conversation.tools import Evidence
from nex.conversation.web_shortlist import shortlist_draft, valid_note
from nex.store import Store
from nex.web_answers import save_pages
from nex.web_html import Page

DATES = {"checkin": "2026-12-21", "checkout": "2026-12-28"}
STATUS = {"status": "ok", "pages_observed": 2, "handoff": True, "searched_dates": DATES}
REQUEST = "Find places for us in Victoria next week."
LEAD = {"page": 3, "candidate": "Bay Studio", "sentence": "Bay Studio overlooks the harbour."}
NOTE = "I searched December 21 to December 28. I couldn't verify availability."
PAGES = [
    Page("Victoria guide", "https://example.org/guide", "Victoria has 368 active rentals."),
    Page("Search", "https://example.org/search", "Results near Victoria."),
    Page("Bay Studio", "https://example.org/rooms/3", "Bay Studio overlooks the harbour."),
]


def draft(*claims, note=NOTE):
    return json.dumps({"claims": claims, "follow_up": note})


class BrowserShortlistTests(unittest.IsolatedAsyncioTestCase):
    async def lookup(self, *responses, status=STATUS, pages=PAGES, question=REQUEST, history=()):
        turn = make_turn(str(uuid4()), "mac", question, "en", "America/Vancouver", history=history,
                         asked_at="2026-12-15T03:40:00+00:00", thinking_mode="auto")
        generate = AsyncMock(side_effect=responses)
        with TemporaryDirectory() as folder:
            store = Store(folder, 0, 2**20)
            shown = [{"number": i, "url": p.url, "title": p.title, "excerpt": p.text}
                     for i, p in enumerate(pages, 1) if i != 2]
            web = Evidence(shown, save_pages(store, pages), "web_lookup", web_coverage="shortlist",
                           web_decision={"work": "direct", "time_basis": "device_clock"}, browser_status=status)
            with patch("nex.conversation.reply.collect", return_value={"web": web}) as collect:
                result = await run(store, turn, Plan(()), generate)
            collect.assert_awaited_once()
            if result["text"] and result["sources"]:
                self.assertEqual([store.source(s)["web_url"] for s in result["sources"]], [p.url for p in pages])
        self.assertEqual(generate.await_count, len(responses))
        return result, [json.loads(c.args[0][1]["content"]) for c in generate.await_args_list]

    async def test_relative_dates_label_the_search_without_proving_inventory(self):
        for question in (REQUEST, "Can you suggest a place in Victoria for the coming week?"):
            with self.subTest(question=question):
                result, (writer, reviewer) = await self.lookup(draft(LEAD), "YES", question=question)
                for data in (writer, reviewer):
                    self.assertEqual(data["question"], question)
                    self.assertEqual(data["calendar"]["today"], "2026-12-14")
                    self.assertEqual(data["calendar"]["next_monday"], DATES["checkin"])
                    self.assertEqual(data["browser_status"], STATUS)
                self.assertEqual(result["text"], LEAD["sentence"] + " [3]\n\n" + NOTE)
                self.assertEqual(reviewer["reply"], result["text"])
                self.assertEqual([p["url"] for p in reviewer["cited_pages"]], [PAGES[2].url])

    async def test_individual_dated_results_precede_catalogs_and_generic_text(self):
        pages = [
            {"number": 2, "title": "Overview", "excerpt": "A general overview. " * 30},
            {"number": 5, "title": "Garden", "excerpt": "Garden Loft in Victoria.", "source": "catalog"},
            {"number": 3, "title": "Bay Studio", "excerpt": PAGES[2].text, "source": "dated_result"},
        ]
        generate = AsyncMock(return_value=draft(LEAD))
        data = {"browser_status": STATUS, "tools": {"web": pages}}
        answer = await shortlist_draft("", data, generate, 420, retry=False)
        shown = json.loads(generate.await_args.args[0][1]["content"])["tools"]["web"]
        self.assertEqual([p["number"] for p in shown], [3, 5, 2])
        self.assertEqual([p["number"] for p in pages], [2, 5, 3])
        self.assertEqual(answer, LEAD["sentence"] + " [3]\n\n" + NOTE)

    async def test_aggregate_and_invented_name_are_replaced_by_verified_option(self):
        count = {"page": 1, "candidate": "Victoria", "sentence": "Victoria has 368 active rentals."}
        wrong = LEAD | {"candidate": "Hidden Bay", "sentence": "Hidden Bay overlooks the harbour."}
        repair = LEAD | {"quotation": "overlooks the harbour"}
        result, (_, rejected, retry, review) = await self.lookup(draft(count, wrong), "NO", draft(repair), "YES")
        self.assertIn(count["sentence"], rejected["reply"])
        self.assertNotIn(wrong["sentence"], rejected["reply"])
        self.assertNotIn("calendar", retry)
        self.assertNotIn("368", result["text"])
        self.assertEqual(review["reply"], result["text"])
        self.assertIn(LEAD["sentence"], result["text"])

    def test_filters_cannot_introduce_unsupported_figures_or_dates_into_note(self):
        for note in ("From December 20 to December 28", "From $21.", "Check https://example.org", "See [3]."):
            self.assertFalse(valid_note(note, STATUS))
        self.assertFalse(valid_note(NOTE))
        self.assertTrue(valid_note(NOTE, STATUS))

    async def test_submitted_dates_cannot_support_a_claim_of_availability(self):
        wrong = LEAD | {"sentence": "Bay Studio is available on December 21."}
        repair = LEAD | {"quotation": "overlooks the harbour"}
        result, (_, retry, review) = await self.lookup(draft(wrong), draft(repair), "YES")
        self.assertNotIn(wrong["sentence"], str(retry))
        self.assertNotIn(wrong["sentence"], review["reply"])
        self.assertEqual(result["text"], review["reply"])

    async def test_complete_recommendation_needs_no_follow_up(self):
        pages = [Page("Comet LX", "https://example.org/cars/lx", "The hatchback has heated seats.")]
        lead = {"page": 1, "candidate": "Comet LX", "sentence": "The Comet LX hatchback has heated seats."}
        result, (_, review) = await self.lookup(draft(lead, note=None), "YES", question="Suggest a compact hatchback.",
                                               pages=pages, status={"status": "ok", "pages_observed": 1})
        self.assertEqual(result["text"], lead["sentence"] + " [1]")
        self.assertEqual(review["reply"], result["text"])

    async def test_stopping_discards_old_pages_and_only_reviews_the_stop(self):
        stopped = STATUS | {"status": "stopped"}
        report = "I stopped the search."
        reply, (writer, review) = await self.lookup(json.dumps({"report": report}), "YES", status=stopped)
        self.assertEqual(reply["text"], report)
        self.assertEqual(reply["sources"], [])
        self.assertEqual(review["proposed_report"], report)
        self.assertEqual(writer["browser_status"], stopped)
        self.assertNotIn("Bay Studio", str((writer, review)))

    async def test_inconclusive_attempt_uses_status_and_history_without_rejected_material(self):
        history = ({"kind": "question", "text": REQUEST}, {"kind": "answer", "text": "How many guests?"})
        report = "I couldn't verify a match for your group."
        reply, (_, _, writer, check) = await self.lookup(
            draft(), draft(), json.dumps({"report": report}), "YES", history=history, question="Just me.")
        self.assertEqual(reply["text"], report)
        self.assertEqual(reply["sources"], [])
        self.assertEqual(writer["request"], "Just me.")
        self.assertEqual(writer["history"][0]["content"], REQUEST)
        self.assertNotIn("Bay Studio", str((writer, check)))
        denied, _ = await self.lookup(json.dumps({"report": "All options are booked."}), "NO", pages=[])
        self.assertEqual((denied["text"], denied["engine"]), ("", "web_verification_failed"))
