"""Check that a model can inspect a promising source and explain a count in depth."""

import json
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from nex.conversation.agent import decide_next_step
from nex.conversation.plan import Plan
from nex.conversation.reply import run
from nex.conversation.routing_prompt import CHECK_PUBLIC_SUMMARY, route_turn
from nex.conversation.sync import make_turn
from nex.conversation.tools import Evidence
from nex.conversation.web_citations import review_web_reply, web_draft
from nex.conversation.web_reading import PageSelection
from nex.passages import article_passage
from nex.store import Store
from nex.web_html import Page


def entry(name, detail=""):
    return {"name": name, "detail": detail}


class WebReadingTests(unittest.IsolatedAsyncioTestCase):
    def test_article_keeps_late_sections_when_the_opening_repeats_the_query(self):
        intro = "The Orchard map shows three paths. " * 240
        sections = ["Ridge", "Mill", "Birch"]
        body = intro + "".join(f"\n{name}\nThe {name} trail runs along the river. " + "More scenery. " * 15 + "\nIt ends here."
                              for name in sections)
        passage = article_passage(body, "Orchard map paths")
        for limit in (2900, 5400):
            with self.subTest(limit=limit):
                selected = article_passage(passage, "Orchard map paths", limit)
                self.assertLessEqual(len(selected), limit)
                self.assertIn("three paths", selected)
                self.assertNotIn("It ends here.", selected)
                for name in sections:
                    self.assertIn(f"{name}\nThe {name} trail runs along the river.", selected)

    async def test_single_bullet_repeating_the_summary_triggers_a_retry(self):
        text = "The park has three paths."
        page = {"number": 5, "title": "Guide", "excerpt": text}
        claim = {"page": 5, "sentence": "According to the guide, " + text.lower(), "items": [entry(text)]}
        generate = AsyncMock(return_value=json.dumps({"claims": [claim]}))
        self.assertIsNone(await web_draft("", {"tools": {"web": [page]}}, generate, 90))

    async def test_model_can_distinguish_missing_explanations_from_rewording_a_public_list(self):
        history = ({"kind": "question", "text": "What are the Orchard trails?"},
                   {"kind": "answer", "text": "Ridge, Mill and Birch. [5]", "engine": "web_lookup"})
        for question, source in (("How do they differ?", "web"), ("Shorten that.", "answer")):
            with self.subTest(question=question):
                turn = make_turn(str(uuid4()), "iphone", question, "en", "UTC", history=history)
                generate = AsyncMock(side_effect=['{"capabilities":["answer"],"language":"en"}',
                                                  json.dumps({"source": source})])
                route = await route_turn(turn, generate, turn.prompt(planning=True))
                self.assertEqual("web" in route.tools, source == "web")
                messages = generate.await_args.args[0]
                self.assertEqual(messages[0]["content"], CHECK_PUBLIC_SUMMARY)
                data = json.loads(messages[1]["content"])
                self.assertEqual(data["latest_message"], question)
                self.assertEqual(data["previous_exchange"][-1]["content"], history[1]["text"])

    async def test_full_passage_from_late_result_reaches_writer_and_verifier(self):
        with TemporaryDirectory() as folder:
            store = Store(folder, 0, 2**20)
            turn = make_turn(str(uuid4()), "mac", "How many routes are there in Orchard?", "en", "UTC", agent_loop=True)
            plan = Plan(({"name": "web", "query": "Orchard routes"},))
            pages = [Page("Overview", f"https://example.org/{i}", "Orchard has three routes.") for i in range(11)]
            detail = "The Ridge overlooks the lake. Mill follows the river. Birch is the shaded trail."
            body = "Orchard has three routes. " + "Park regulations. " * 95 + detail
            pages.append(Page("Trail guide", "https://example.org/guide", body))
            summary = "There are three routes."
            items = [entry("Ridge", "lake views"), entry("Mill", "follows the river"), entry("Birch", "shaded")]
            generate = AsyncMock(side_effect=[
                json.dumps({"action": "read", "read_pages": [12]}),
                json.dumps({"claims": [{"page": 12, "sentence": summary, "items": items}]}),
                "YES",
            ])
            with patch("nex.web_answers.lookup", return_value=pages) as lookup:
                answer = await run(store, turn, plan, generate)
            lookup.assert_called_once()
            review, draft, verification = [json.loads(call.args[0][1]["content"]) for call in generate.await_args_list]
            preview = review["collected"]["web"][0]
            self.assertEqual(preview["number"], 12)
            self.assertLess(len(preview["more"]), len(body))
            selected, = draft["tools"]["web"]
            self.assertIn(detail, selected["excerpt"])
            self.assertEqual(verification["cited_pages"], [selected])
            self.assertEqual(answer["text"], summary + " [12]\n- Ridge — lake views\n- Mill — follows the river\n- Birch — shaded")
            self.assertEqual(verification["reply"], answer["text"])
            self.assertEqual(store.source(answer["sources"][11])["web_url"], pages[11].url)

    async def test_items_cannot_change_citations_or_inject_structure(self):
        data = {"tools": {"web": [{"number": 5, "title": "Guide", "excerpt": "Three paths"}]}}
        invalid = [entry("Ridge [1]"), entry("Ridge", "Fast\n- Another"), entry("Hill", "15 miles"),
                   entry(""), True, entry("birch"), entry("Hill", "[1]"), entry("Ridge", None)]
        cases = [[entry("Birch"), item] for item in invalid]
        for items in (*cases, [entry(chr(65 + i)) for i in range(21)], "Birch"):
            with self.subTest(items=items):
                claim = {"page": 5, "sentence": "Three paths", "items": items}
                generate = AsyncMock(return_value=json.dumps({"claims": [claim]}))
                self.assertIsNone(await web_draft("", data, generate, 90))

    async def test_retry_retains_source_number_and_list_from_detailed_page(self):
        short = {"number": 1, "title": "Headline", "excerpt": "There are several paths."}
        full = {"number": 7, "title": "Trail map", "excerpt": "Routes through the park. " * 20 + "Ridge and Mill."}
        data = {"tools": {"web": [short, full]}}
        claim = {"page": 7, "sentence": "The map shows two paths.", "items": [entry("Ridge"), entry("Mill")]}
        generate = AsyncMock(return_value=json.dumps({"claims": [claim]}))
        answer = await web_draft("", data, generate, 90, retry=True)
        self.assertEqual(answer, "The map shows two paths. [7]\n- Ridge\n- Mill")
        messages = generate.await_args.args[0]
        self.assertEqual(json.loads(messages[1]["content"])["tools"]["web"], [full])
        self.assertEqual(data["tools"]["web"], [short, full])

    async def test_disputed_comparison_can_recover_a_verified_breakdown_from_one_guide(self):
        turn = make_turn(str(uuid4()), "iphone", "How many paths are there?", "en", "UTC")
        pages = [{"number": 1, "title": "Walks", "excerpt": "Three walks include shortcuts."},
                 {"number": 2, "title": "Map", "excerpt": "Two main paths. Ridge climbs. Mill follows the river."}]
        evidence = {"web": Evidence(pages, ["walks", "map"], "web_lookup")}
        claim = {"page": 2, "items": [entry("Ridge", "climbs"), entry("Mill", "follows the river")],
                 "sentence": "The map lists two main paths."}
        expected = claim["sentence"] + " [2]\n- Ridge — climbs\n- Mill — follows the river"
        for repair in (False, True):
            with self.subTest(quote_recovery=repair):
                draft = claim | {"quotation": "Two main paths."} if repair else claim
                retry = ['{"claims":[]}'] if repair else []
                generate = AsyncMock(side_effect=["NO", *retry, json.dumps({"claims": [draft]}), "YES"])
                answer = await review_web_reply(turn, "Five paths. [1] [2]", evidence, generate, "",
                                                {"tools": {"web": pages}}, 400, approvals=())
                self.assertEqual(answer, expected)
                for call in generate.await_args_list[1:-1]:
                    schema = call.args[0].response_format["json_schema"]["schema"]["properties"]["claims"]
                    self.assertEqual(schema["maxItems"], 1)
                    self.assertIn("items", schema["items"]["required"])
                review = json.loads(generate.await_args.args[0][1]["content"])
                self.assertEqual(review["reply"], expected)
                self.assertEqual(review["cited_pages"], [pages[1]])

    async def test_selection_is_limited_to_visible_ids_and_never_invokes_a_tool(self):
        pages = [{"number": i, "title": "Guide", "excerpt": "Three routes"} for i in range(1, 24)]
        web = Evidence(pages, [str(i) for i in range(1, 24)], "web_lookup")
        for selection in ([10], [24], [True], ["1"], [], [1, 2, 3], [1, {}], [22, 1]):
            with self.subTest(selection=selection):
                generate = AsyncMock(return_value=json.dumps({"action": "read", "read_pages": selection}))
                result = await decide_next_step("Which trails?", {"web": web}, set(), {"web"}, generate)
                self.assertEqual(result, PageSelection((22, 1)) if selection == [22, 1] else [])
                schema = generate.await_args.args[0].response_format["json_schema"]["schema"]
                read, search = schema["anyOf"]
                self.assertNotIn(10, read["properties"]["read_pages"]["items"]["enum"])
                self.assertEqual(search["required"], ["action", "tools"])

    async def test_missing_details_can_prompt_a_further_search(self):
        page = {"number": 1, "title": "Trail guide", "excerpt": "The routes are shown in a separate table."}
        evidence = {"web": Evidence([page], ["guide"], "web_lookup")}
        tool = {"name": "web", "query": "Orchard trail names table"}
        generate = AsyncMock(return_value=json.dumps({"action": "call_tools", "tools": [tool]}))
        result = await decide_next_step("Which trails?", evidence, set(), {"web"}, generate)
        self.assertEqual(result, [tool])

    async def test_last_review_uses_retrieved_pages_without_a_new_search(self):
        page = {"number": 4, "title": "Guide", "excerpt": "Three routes through the park."}
        evidence = {"web": Evidence([page], ["a", "b", "c", "guide"], "web_lookup")}
        generate = AsyncMock(side_effect=[
            '{"action":"call_tools","tools":[{"name":"web","query":"another guide"}]}',
            '{"action":"read","read_pages":[4]}',
        ])
        async def review():
            return await decide_next_step("Which routes?", evidence, set(), {"web"}, generate, final=True)

        self.assertEqual(await review(), [])
        self.assertEqual(await review(), PageSelection((4,)))
        messages = generate.await_args.args[0]
        self.assertEqual(json.loads(messages[1]["content"])["available_tools"], {})
        self.assertNotIn("tools", messages.response_format["json_schema"]["schema"]["properties"])
