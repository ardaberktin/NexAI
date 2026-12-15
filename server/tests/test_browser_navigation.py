"""Live browsing through the ordinary model-driven search and Chat entry points."""

import base64
import json
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from nex.conversation.agent import decide_next_step
from nex.conversation.browser_actions import Navigator, validated_action
from nex.conversation.browser_dates import calendar_context
from nex.conversation.browser_evidence import result_pages, visit_results
from nex.conversation.chat_tools import ChatTools
from nex.conversation.plan import Plan
from nex.conversation.reply import collect, run
from nex.conversation.sync import make_turn
from nex.conversation.tools import Evidence
from nex.store import Store
from nex.studio.browser_cards import document_links
from nex.studio.stay_results import regional_page, stay_search
from nex.web_html import Page

DIRECTORY = "https://www.airbnb.ca/victoria-canada/stays"
DATES = {"checkin": "2026-12-21", "checkout": "2026-12-28"}
SEARCH = "https://www.airbnb.ca/s/victoria-canada/homes?checkin=2026-12-21&checkout=2026-12-28"
LISTING = "https://www.airbnb.ca/rooms/100?check_in=2026-12-21&check_out=2026-12-28"
SELECT = {"action": "browse", "read_pages": [1], "coverage": "shortlist", "time_basis": "device_clock", "work": "direct"}
CONTROL = {"id": 7, "kind": "search", "label": "Where"}


def entry(key=100, **kwargs):
    encoded = base64.b64encode(f"DemandStayListing:{key}".encode()).decode()
    return {"demandStayListing": {"id": encoded}, "title": "Guest suite in Victoria", "subtitle": "Harbour Loft",
            "structuredDisplayPrice": {"primaryLine": {"accessibilityLabel": "$700 CAD total"}}, **kwargs}


def document(*rows, dates=DATES):
    filters = [{"key": k, "valueType": "DATE", "value": {"dateValue": v}} for k, v in dates.items()]
    results = {"results": {"filters": filters, "searchResults": list(rows)}}
    data = {"niobeClientData": [["public", {"data": {"presentation": {"staysSearch": results}}}]]}
    return f'<script type="application/json">{json.dumps(data)}</script>'


def page(url=DIRECTORY, links=(), **params):
    return {"title": "Victoria", "url": url, "text": "Public results", "controls": [CONTROL],
            "links": list(links), "outcome": "opened", "remaining": 5, "resumed": False} | params


def turn(text, **params):
    return make_turn(str(uuid4()), "iphone", text, "en", "America/Vancouver",
                     agent_loop=True, asked_at="2026-12-15T03:00:00+00:00", **params)


class NavigationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(folder.name, 0, 2**20)
        self.plan = Plan(({"name": "web", "query": "Victoria rentals"},))

    def test_dates_require_matching_provider_state_and_no_alternate_stay(self):
        html = document(entry(), entry(101, listingParamOverrides=DATES | {"checkout": "2026-12-27"}),
                        entry(102, demandStayListing={"id": "bad"}), None)
        card, = document_links(SEARCH, html)
        self.assertEqual((card["url"], card["text"]), (LISTING, "Harbour Loft"))
        self.assertIn("$700 CAD total", card["context"])
        self.assertEqual(document_links(SEARCH, document(entry(), dates={})), [])
        self.assertEqual(document_links(SEARCH.replace("28", "29"), html), [])
        self.assertEqual(document_links(SEARCH.replace("airbnb.ca", "another.org"), html), [])
        self.assertIsNone(stay_search("https://airbnb.ca.example.org/town/stays"))
        self.assertEqual(calendar_context("2026-12-27T23:00:00-08:00")["following_monday"], "2027-01-04")

    def test_regional_catalog_uses_only_public_destination_on_the_same_provider(self):
        html = '<form method="post" action="https://www.airbnb.ca/v2/domain_switch/handoff"><input value="secret"></form>'
        self.assertEqual(regional_page(SEARCH.replace(".ca/", ".com/"), html), SEARCH)
        self.assertIsNone(regional_page(SEARCH, html))
        self.assertIsNone(regional_page(SEARCH, html.replace("airbnb.ca", "other.org")))
        self.assertIsNone(regional_page("https://example.org/stays", html))

    def test_public_structured_list_never_confuses_links_or_documents(self):
        item = {"name": "Orchard", "description": "Twin beds", "url": "/loft"}
        body = {"@type": "ItemList", "itemListElement": [{"@type": "ListItem", "item": item}]}
        html = f'<script type="application/ld+json">{json.dumps(body)}</script>'
        card, = document_links("https://example.org/rooms", html)
        self.assertEqual(card["url"], "https://example.org/loft")
        self.assertEqual(document_links(DIRECTORY, html.replace("/loft", "https://another.org/loft")), [])
        self.assertEqual(document_links(DIRECTORY, html.replace("/loft", "/checkout")), [])
        self.assertEqual(document_links(DIRECTORY, html.replace("ItemList", '"')), [])

    async def test_stay_filter_has_no_page_text_and_honors_explicit_or_absent_dates(self):
        for decision, expected in (({"period": "dates", **DATES}, SEARCH), ({"period": "undated"}, None),
                                   ({"period": "dates", **DATES, "checkout": "2026-12-18"}, None)):
            model = AsyncMock(return_value=json.dumps(decision))
            choose = Navigator(turn("A room for my trip"), model)
            self.assertEqual(await choose.choose_dates(stay_search(DIRECTORY)), expected)
            self.assertNotIn("page_title", json.loads(model.await_args.args[0][1]["content"]))

    async def test_date_filter_corrects_conflicting_windows_before_navigation(self):
        decision = {"period": "dates", "checkin": "2027-02-07", "checkout": "2027-02-11"}
        model = AsyncMock(side_effect=['{"period":"next_week"}', json.dumps(decision)])
        choose = Navigator(turn("Where could we stay in Banff from February 7 to 11?"), model)
        self.assertEqual(await choose.choose_dates("https://www.airbnb.ca/s/banff/homes"),
                         "https://www.airbnb.ca/s/banff/homes?checkin=2027-02-07&checkout=2027-02-11")
        self.assertIn("validation", json.loads(model.await_args.args[0][1]["content"]))

    async def test_provider_selection_dates_and_actual_citations(self):
        for text in ("Find Airbnbs for me in Victoria BC for next week.",
                     "Which Victoria Airbnb stays could I look at the following week?"):
            decisions = [SELECT, {"period": "next_week"},
                         {"claims": [{"page": 1, "candidate": "Harbour Loft",
                                      "sentence": "Harbour Loft is a guest suite in Victoria."}],
                          "follow_up": "I checked December 21 to December 28."}]
            model = AsyncMock(side_effect=[*map(json.dumps, decisions), "YES"])

            async def browse(store, url, decide):
                self.assertEqual(url, DIRECTORY)
                first = page()
                self.assertEqual(await decide(first), {"action": "open", "url": SEARCH})
                second = page(SEARCH, document_links(SEARCH, document(entry())))
                self.assertEqual(await decide(second), {"action": "finish"})
                return {"status": "ok", "pages": [first, second]}

            with self.subTest(text=text), patch("nex.conversation.browser_evidence.explore", side_effect=browse), \
                    patch("nex.web_answers.lookup", return_value=[Page("Catalog", DIRECTORY, "Area totals only")]):
                answer = await run(self.store, turn(text, thinking_mode="auto"), self.plan, model)
                self.assertIn("Harbour Loft", answer["text"])
                self.assertEqual(self.store.source(answer["sources"][0])["web_url"], LISTING)
                inputs = [json.loads(call.args[0][1]["content"]) for call in model.await_args_list]
                self.assertEqual(inputs[1]["request"], text)
                self.assertEqual(inputs[1]["today"], "2026-12-14")
                self.assertEqual(inputs[-1]["browser_status"]["searched_dates"], DATES)
                self.assertIn("Harbour Loft", inputs[-1]["cited_pages"][0]["excerpt"])

    async def test_static_lookup_no_takeover_and_no_forged_result(self):
        web = Evidence([{"title": "A", "url": DIRECTORY, "number": 1, "excerpt": "Inventory"}], ["id"])
        for selection, enabled in ((SELECT, False), (SELECT | {"read_pages": [9]}, True),
                                   (SELECT | {"read_pages": [True]}, True)):
            model = AsyncMock(return_value=json.dumps(selection))
            result = await decide_next_step("Read it", {"web": web}, set(), {"web"}, model, browser=enabled)
            self.assertFalse(result)
        with patch("nex.conversation.browser_evidence.explore") as browser, \
                patch("nex.web_answers.lookup", return_value=[Page("Catalog", DIRECTORY, "Market report")]):
            model = AsyncMock(return_value=json.dumps({"action": "read", "read_pages": [1]}))
            await collect(self.store, turn("How many rentals are there?"), self.plan, model, False, None)
            request = turn("Find rentals", private_tools=frozenset({"browser"}))
            await collect(self.store, request, self.plan, AsyncMock(return_value=json.dumps(SELECT)), False, None)
            off = turn("Find rentals", tool_modes=ChatTools(web="off"))
            await collect(self.store, off, self.plan, AsyncMock(return_value='{"action":"done"}'), False, None)
            browser.assert_not_called()

    async def test_stop_no_retry_and_missing_decision_no_answer(self):
        for outcome in ("stopped", "missing"):
            async def browse(store, url, decide, outcome=outcome):
                if outcome == "missing":
                    await decide(page())
                return {"status": "stopped", "pages": []}
            model = AsyncMock(side_effect=[json.dumps(SELECT), None if outcome == "missing" else '{"report":"Stopped."}', "YES"])
            with patch("nex.conversation.browser_evidence.explore", side_effect=browse) as visit, \
                    patch("nex.web_answers.lookup", return_value=[Page("Catalog", DIRECTORY, "Market report")]):
                answer = await run(self.store, turn("Find options"), self.plan, model)
                visit.assert_awaited_once()
                self.assertEqual(answer["sources"], [])
                self.assertEqual(answer["engine"], "model_unavailable" if outcome == "missing" else "local_model")

    async def test_handoff_and_private_results_do_not_reuse_old_cards_or_archive_data(self):
        before = page(SEARCH, document_links(SEARCH, document(entry())))
        after = page("https://example.org/changed", resumed=True, text="New choices")
        self.assertEqual(result_pages([before, after], True)[0][0].text, "New choices")
        self.assertFalse(any(kind == "dated_result" for _, kind in result_pages(
            [before, page(SEARCH.replace("28", "29"))], True)))
        web = Evidence([{"url": DIRECTORY}], ["url"], web_coverage="shortlist")
        with patch("nex.conversation.browser_evidence.explore", return_value={"status": "ok", "pages": [before, after]}), \
                patch("nex.conversation.browser_evidence.save_pages") as archive:
            await visit_results(self.store, turn("Show the rooms", private_chat=True), web, AsyncMock())
            archive.assert_not_called()
        self.assertEqual(web.sources, [after["url"]])
        self.assertTrue(web.browser_status["handoff"])
        self.assertNotIn("searched_dates", web.browser_status)

    async def test_control_constraints_and_followup_context(self):
        prior = ({"kind": "question", "text": "Look for a cottage"}, {"kind": "answer", "text": "Which city?"})
        model = AsyncMock(return_value='{"action":"search","id":7,"text":"Victoria"}')
        decide = Navigator(turn("Try Victoria instead", history=prior), model)
        self.assertEqual((await decide(page("https://example.org/find")))["text"], "Victoria")
        self.assertIn("cottage", json.loads(model.await_args.args[0][1]["content"])["history"][0]["content"])
        for decision in ({"action": "search", "id": 7, "text": "from a page"},
                         {"action": "click", "id": True}, {"action": "open", "url": DIRECTORY},
                         {"action": "stay_dates", "checkin": "2026-12-28", "checkout": "2026-12-21"}):
            self.assertIsNone(validated_action("Try Victoria instead", decision, [CONTROL]))
