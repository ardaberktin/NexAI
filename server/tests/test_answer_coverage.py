"""Check first-turn completeness without inferring the user's intent in application code."""

import json
import unittest
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

from nex.conversation.agent import decide_next_step
from nex.conversation.reply import compose
from nex.conversation.sync import make_turn
from nex.conversation.tools import Evidence
from nex.conversation.web_claims import render_claims
from nex.response_style import EXPLAIN
from nex.web_answers import finish_lookup
from nex.web_evidence import page_evidence, page_previews
from nex.web_html import parse_page
from nex.web_transport import Document


def request(question, *, spoken=False):
    return make_turn(str(uuid4()), "iphone", question, "en", "UTC", spoken=spoken)


def arguments(call):
    return json.loads(call.args[0][1]["content"])


class AnswerCoverageTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.page = {"number": 3, "title": "Passes", "excerpt": "Three passes are sold. "
                     "Day covers admission. Plus adds parking. Family admits four people."}
        self.web = Evidence([self.page], ["a", "b", "c"], "web_lookup")
        self.claim = {"page": 3, "total": 3, "coverage": "complete", "sentence": "There are three passes.",
                      "items": [{"name": "Day", "detail": "admission"},
                                {"name": "Plus", "detail": "includes parking"},
                                {"name": "Family", "detail": "admits four people"}]}

    async def select(self, question, coverage):
        generate = AsyncMock(return_value=json.dumps({"action": "read", "read_pages": [3], "coverage": coverage}))
        choice = await decide_next_step(question, {"web": self.web}, set(), {"web"}, generate)
        self.assertEqual(arguments(generate.await_args)["latest_request"], question)
        return choice

    async def test_the_model_controls_detail_for_the_same_request(self):
        question = "What are the admission options?"
        for coverage in ("explain_each", "standard", "brief"):
            with self.subTest(coverage=coverage):
                choice = await self.select(question, coverage)
                choice.apply(self.web)
                self.assertEqual(self.web.web_coverage, coverage)
                self.assertEqual(self.web.data, [self.page])
        self.assertEqual(await self.select(question, ["brief"]), [])

    def test_late_table_preserves_cells_headings_and_scope_in_preview_and_evidence(self):
        filler = "".join(f"<p>Trail map instructions and visitor information for park {i}.</p>" for i in range(130))
        html = f"""<main>{filler}<h2>Trail passes</h2><table>
            <tr><th>Pass</th><th>Entry</th><th>Includes</th></tr>
            <tr><td>Day</td><td>Gate A</td><td><b>One</b> person</td></tr>
            <tr><td>Plus</td><td>Gate A</td><td>One person and parking</td></tr>
            <tr><td>Family</td><td>Gate B</td><td>Four people<span hidden>wrong</span></td></tr>
            </table><p>These are the three passes for summer only.</p>{filler}</main>"""
        page = parse_page(Document("https://example.org/trails", html, "text/html"))
        evidence = page_evidence(9, page, "Trail passes")
        preview, = page_previews([evidence], "What passes are there?")
        self.assertIn("Pass | Entry | Includes", preview["more"])
        for row in ("Day | Gate A | One person", "Plus | Gate A | One person and parking",
                    "Family | Gate B | Four people", "summer only"):
            self.assertIn(row, evidence["excerpt"])
        self.assertNotIn("wrong", evidence["excerpt"])
        self.assertLessEqual(len(evidence["excerpt"]), 5400)

    async def test_incomplete_first_draft_repaired_before_the_first_reply(self):
        for question in ("How many passes are there?", "Walk me through the passes on sale."):
            with self.subTest(question=question):
                choice = await self.select(question, "explain_each")
                choice.apply(self.web)
                truncated = self.claim | {"items": self.claim["items"][:2]}
                complete = self.claim | {"quotation": "Three passes are sold."}
                generate = AsyncMock(side_effect=[json.dumps({"claims": [truncated]}),
                                                  json.dumps({"claims": [complete]}), "YES"])
                answer = await compose(request(question), {"web": self.web}, generate)
                self.assertEqual(answer, "There are three passes. [3]\n- Day — admission\n"
                                         "- Plus — includes parking\n- Family — admits four people")
                first, retry, verification = generate.await_args_list
                self.assertEqual(arguments(first)["question"], question)
                self.assertEqual(arguments(retry)["pages"], [self.page])
                self.assertEqual(arguments(verification)["reply"], answer)
                self.assertEqual(arguments(verification)["cited_pages"], [self.page])

    def test_complete_totals_require_distinct_explained_items(self):
        items = self.claim["items"]
        for change in ({"total": True}, {"total": -1}, {"total": None}, {"total": 4}, {"items": []},
                       {"items": items[:2] + [items[0]]}, {"items": items[:2] + [{"name": "Family", "detail": ""}]}):
            with self.subTest(change=change):
                self.assertIsNone(render_claims({"claims": [self.claim | change]}, {3: self.page},
                                                quotation=False, explain_each=True))

    async def test_incomplete_guide_can_explain_its_limits_without_inventing_a_third_option(self):
        self.web.web_coverage = "explain_each"
        self.page["excerpt"] = "Three passes are sold. Day covers admission. Plus adds parking."
        claim = self.claim | {"coverage": "partial", "items": self.claim["items"][:2],
                              "sentence": "The guide counts three passes but describes only two."}
        generate = AsyncMock(side_effect=[json.dumps({"claims": [claim]}), "YES"])
        answer = await compose(request("How many passes?"), {"web": self.web}, generate)
        self.assertIn(claim["sentence"], answer)
        self.assertNotIn("Family", answer)
        self.assertEqual(arguments(generate.await_args)["reply"], answer)

    async def test_explicit_brief_answer_does_not_require_items(self):
        question = "Just the number of passes, please."
        (await self.select(question, "brief")).apply(self.web)
        generate = AsyncMock(side_effect=['{"claims":[{"page":3,"sentence":"Three."}]}', "YES"])
        answer = await compose(request(question), {"web": self.web}, generate)
        self.assertEqual(answer, "Three. [3]")
        schema = generate.await_args_list[0].args[0].response_format["json_schema"]["schema"]
        self.assertNotIn("items", schema["properties"]["claims"]["items"]["properties"])

    async def test_general_explanation_instructions_reach_both_chat_and_speech(self):
        for spoken in (False, True):
            question = "Why do the tides change?"
            generate = AsyncMock(return_value="Model explanation.")
            answer = await compose(request(question, spoken=spoken), {}, generate)
            self.assertEqual(answer, "Model explanation.")
            self.assertIn(EXPLAIN, generate.await_args.args[0][0]["content"])
            self.assertEqual(arguments(generate.await_args)["question"], question)

    def test_failed_legacy_verification_never_speaks_a_diagnostic(self):
        speak = Mock()
        result = finish_lookup([self.page], ["a", "b", "c"], "Provider error", "Unsupported", "en", emit=speak)
        self.assertEqual((result["engine"], result["text"]), ("web_verification_failed", ""))
        speak.assert_not_called()
