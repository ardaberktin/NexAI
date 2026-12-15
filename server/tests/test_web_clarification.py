"""Keep unverified suggestions out of conversational clarifications."""

import json
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from nex.conversation.plan import Plan
from nex.conversation.reply import run
from nex.conversation.sync import make_turn
from nex.conversation.tools import Evidence
from nex.conversation.web_clarification import search_clarification
from nex.store import Store
from nex.web_html import Page

REQUEST = "Could you suggest a place to stay around Victoria, British Columbia next week?"
QUESTION = "Which dates are you checking in and out?"


def turn(**options):
    return make_turn(str(uuid4()), "iphone", REQUEST, "en", "America/Vancouver",
                     agent_loop=True, thinking_mode="auto", **options)


def web(coverage="shortlist"):
    return Evidence([], ["source"], "web_lookup", web_coverage=coverage)


class SearchClarificationTests(unittest.IsolatedAsyncioTestCase):
    async def test_rejected_leads_give_way_to_an_independently_reviewed_question(self):
        page = Page("Stay", "https://example.org/stay", "An island retreat away from the city.")
        choice = {"action": "read", "read_pages": [1], "coverage": "shortlist",
                  "work": "direct", "time_basis": "supplied"}
        claim = {"page": 1, "candidate": "island retreat", "sentence": "This island retreat is in Victoria."}
        first = {"claims": [claim], "follow_up": "When are you arriving?"}
        retry = first | {"claims": [claim | {"quotation": "island retreat"}]}
        generate = AsyncMock(side_effect=[json.dumps(choice), json.dumps(first), "NO",
                                          json.dumps(retry), "NO", json.dumps({"question": QUESTION}), "YES"])
        plan = Plan(({"name": "web", "query": "accommodation around Victoria"},))
        with TemporaryDirectory() as folder, patch("nex.web_answers.lookup", return_value=[page]) as search:
            result = await run(Store(folder, 0, 2**20), turn(), plan, generate)
        search.assert_called_once()
        self.assertEqual(result, {"text": QUESTION, "language": "en", "engine": "local_model", "sources": []})
        ask, review = [json.loads(c.args[0][1]["content"]) for c in generate.await_args_list[-2:]]
        self.assertEqual(ask, {"request": REQUEST, "history": [], "language": "en"})
        self.assertEqual(review, ask | {"proposed_question": QUESTION})

    async def test_unsafe_or_unhelpful_output_is_withheld(self):
        for candidate in ("", "See [1]?", "December 18?", "Visit https://example.org?",
                          "First line\nSecond line", "x" * 241):
            generate = AsyncMock(return_value=json.dumps({"question": candidate}))
            self.assertIsNone(await search_clarification(turn(), {"web": web()}, generate))
            generate.assert_awaited_once()
        for verdict in ("NO", "maybe"):
            generate = AsyncMock(side_effect=[json.dumps({"question": "The room is free. Shall I book?"}), verdict])
            self.assertIsNone(await search_clarification(turn(), {"web": web()}, generate))
            self.assertEqual(generate.await_count, 2)

    async def test_only_standalone_shortlists_get_a_question(self):
        generate = AsyncMock()
        for evidence in ({"web": web("standard")}, {"web": web("brief")}, {"web": web("explain_each")},
                         {"web": web(), "gmail": web()}, {"web": Evidence([], [], web_coverage="shortlist")}):
            self.assertIsNone(await search_clarification(turn(), evidence, generate))
        self.assertIsNone(await search_clarification(turn(attachments=("example",)), {"web": web()}, generate))
        generate.assert_not_awaited()
