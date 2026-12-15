"""Exercise open-ended web discovery through the interactive tool and citation loop."""

import json
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from nex.conversation.clock import CLOCK_GUIDANCE
from nex.conversation.plan import Plan
from nex.conversation.reply import run
from nex.conversation.sync import make_turn
from nex.store import Store
from nex.web_html import Page

DECLINE = json.dumps({"question": ""})
QUESTION = "Find Airbnbs for me in Victoria BC for next week."
PAGES = [
    Page("Overview", "https://example.org/overview", "A guide to Victoria."),
    Page("Harbour", "https://example.org/harbour", "Harbour House has a balcony. Enter dates to check rates."),
    Page("Garden", "https://example.org/garden", "Garden Loft lists $180 per night. " + "A garden view. " * 24),
]
HARBOUR = {"page": 2, "candidate": "Harbour House", "sentence": "Harbour House has a balcony."}
GARDEN = {"page": 3, "candidate": "Garden Loft", "sentence": "Garden Loft lists $180 per night."}
QUOTED = HARBOUR | {"quotation": "House has a balcony"}
FOLLOW_UP = "I couldn't confirm availability for next week. How many guests are traveling?"


def draft(*claims, follow_up=FOLLOW_UP):
    return json.dumps({"claims": claims, "follow_up": follow_up})


def payload(messages):
    return json.loads(messages[1]["content"])


class WebShortlistTests(unittest.IsolatedAsyncioTestCase):
    async def lookup(self, *responses, question=QUESTION):
        choice = {"action": "read", "read_pages": [2, 3], "coverage": "shortlist",
                  "work": "direct", "time_basis": "device_clock"}
        generate = AsyncMock(side_effect=[json.dumps(choice), *responses])
        turn = make_turn(str(uuid4()), "iphone", question, "en", "America/Vancouver",
                         agent_loop=True, thinking_mode="auto")
        plan = Plan(({"name": "web", "query": "Victoria BC short term rentals"},))
        with TemporaryDirectory() as folder, patch("nex.web_answers.lookup", return_value=PAGES) as search:
            result = await run(Store(folder, 0, 2**20), turn, plan, generate)
        search.assert_called_once()
        self.assertEqual(generate.await_count, 1 + len(responses))
        return result, [call.args[0] for call in generate.await_args_list]

    async def test_model_selects_shortlist_and_verifies_the_full_reply(self):
        for question in (QUESTION, "Where could we stay in Victoria next week?"):
            with self.subTest(question=question):
                result, (reader, writer, review) = await self.lookup(
                    draft(HARBOUR, GARDEN, follow_up=FOLLOW_UP), "YES", question=question)
                self.assertEqual(payload(reader)["latest_request"], question)
                self.assertEqual(payload(reader)["collected"]["web"][0]["host"], "example.org")
                self.assertEqual(payload(writer)["question"], question)
                self.assertIn("local_date", payload(writer))
                self.assertNotIn(CLOCK_GUIDANCE, writer[0]["content"])
                schema = writer.response_format["json_schema"]["schema"]
                self.assertIn("follow_up", schema["required"])
                claims = schema["properties"]["claims"]
                self.assertEqual((claims.get("minItems", 0), claims["maxItems"]), (0, 3))
                self.assertEqual(set(claims["items"]["required"]), {"page", "candidate", "sentence"})
                expected = f"{HARBOUR['sentence']} [2]\n\n{GARDEN['sentence']} [3]\n\n{FOLLOW_UP}"
                self.assertEqual((result["engine"], result["text"]), ("web_lookup", expected))
                self.assertEqual(payload(review)["reply"], expected)
                self.assertEqual([page["number"] for page in payload(review)["cited_pages"]], [2, 3])

    async def test_market_statistics_can_answer_a_request_for_a_total(self):
        question = "How many short-term listings are active in Victoria?"
        page = Page("Survey", "https://example.org/report", "The survey counts 368 active listings in Victoria.")
        choice = {"action": "read", "read_pages": [1], "coverage": "standard",
                  "work": "direct", "time_basis": "supplied"}
        sentence = "The survey reports 368 active listings in Victoria."
        ordinary = {"claims": [{"page": 1, "sentence": sentence, "items": []}]}
        generate = AsyncMock(side_effect=[json.dumps(choice), json.dumps(ordinary), "YES"])
        turn = make_turn(str(uuid4()), "mac", question, "en", "UTC", agent_loop=True, thinking_mode="auto")
        plan = Plan(({"name": "web", "query": "active listing count Victoria"},))
        with TemporaryDirectory() as folder, patch("nex.web_answers.lookup", return_value=[page]):
            result = await run(Store(folder, 0, 2**20), turn, plan, generate)
        self.assertEqual(result["text"], sentence + " [1]")
        reader, writer, review = [payload(call.args[0]) for call in generate.await_args_list]
        self.assertEqual(reader["latest_request"], question)
        self.assertNotIn("web_coverage", writer)
        self.assertEqual(review["reply"], result["text"])

    async def test_rejected_availability_repaired_from_a_short_snippet(self):
        unsupported = HARBOUR | {"sentence": "Harbour House is available next week."}
        result, (_, _, first, retry, final) = await self.lookup(draft(unsupported), "NO", draft(QUOTED), "YES")
        self.assertIn(unsupported["sentence"], payload(first)["reply"])
        self.assertIn(PAGES[1].text, retry[1]["content"])
        self.assertNotIn("local_date", payload(retry))
        schema = retry.response_format["json_schema"]["schema"]
        self.assertIn("quotation", schema["properties"]["claims"]["items"]["required"])
        self.assertEqual(result["text"], "Harbour House has a balcony. [2]\n\n" + FOLLOW_UP)
        self.assertEqual(payload(final)["reply"], result["text"])
        self.assertEqual([page["number"] for page in payload(final)["cited_pages"]], [2])

    async def test_unsupported_claims_never_reach_the_verifier(self):
        invalid = [
            draft(HARBOUR | {"sentence": "Harbour House is open December 21."}),
            draft(HARBOUR | {"sentence": "Harbour House costs $180."}),
            draft(HARBOUR | {"sentence": "Harbour House has a balcony. [3]"}),
            draft(HARBOUR, follow_up="Which dates? [3]"),
            draft(HARBOUR, follow_up=""),
            draft(GARDEN, follow_up="Harbour House also costs $180."),
            draft(GARDEN, follow_up="a" * 501),
            draft(HARBOUR | {"page": 1}),
            draft(HARBOUR | {"candidate": ""}),
            draft(HARBOUR | {"candidate": "Garden Loft", "sentence": "Garden Loft has a balcony."}),
            draft(HARBOUR | {"sentence": "A listing with a balcony."}),
            draft(HARBOUR | {"sentence": "Harbour House: https://example.org/other"}),
            draft({"page": 2, "sentence": "Victoria has many short-term listings."}),
            draft(follow_up=FOLLOW_UP),
        ]
        for first in invalid:
            with self.subTest(first=first):
                result, _ = await self.lookup(first, draft(QUOTED | {"quotation": "Garden Loft lists"}), DECLINE)
                self.assertEqual((result["engine"], result["text"]), ("web_verification_failed", ""))

    async def test_drop_the_whole_unsupported_lead_and_verify_the_rest(self):
        wrong = HARBOUR | {"sentence": "Harbour House costs $180."}
        first = draft(wrong, GARDEN, GARDEN)
        result, (_, _, review) = await self.lookup(first, "YES")
        self.assertEqual(result["engine"], "web_lookup")
        self.assertEqual(result["text"], GARDEN["sentence"] + " [3]\n\n" + FOLLOW_UP)
        self.assertEqual(payload(review)["reply"], result["text"])
        self.assertEqual([page["number"] for page in payload(review)["cited_pages"]], [3])
        rejected, _ = await self.lookup(first, "NO", draft(QUOTED), "NO", DECLINE)
        self.assertEqual(rejected["engine"], "web_verification_failed")

    async def test_repair_invalid_scope_on_quoted_retry_and_verify_complete_answer(self):
        dated = "Availability is unconfirmed for December 15 to 22. Which dates?"
        result, (_, _, _, rewrite, review) = await self.lookup(
            draft(HARBOUR, follow_up=dated), draft(QUOTED, follow_up=dated),
            json.dumps({"follow_up": FOLLOW_UP}), "YES")
        lead = HARBOUR["sentence"] + " [2]"
        self.assertEqual(payload(rewrite), {"question": QUESTION, "language": "en", "leads": [lead]})
        self.assertEqual(result["text"], lead + "\n\n" + FOLLOW_UP)
        self.assertEqual(payload(review)["reply"], result["text"])
        self.assertEqual(result["engine"], "web_lookup")

    async def test_failed_note_repair_never_releases_an_unverified_lead(self):
        retry = draft(QUOTED, follow_up="December 15?")
        for repair, status in ((None, "model_unavailable"), ("", "model_unavailable"),
                               ('{"follow_up":"See [1]"}', "web_verification_failed"),
                               ('{"follow_up":"December 18?"}', "web_verification_failed")):
            with self.subTest(repair=repair):
                fallback = [DECLINE] if status == "web_verification_failed" else []
                reply, _ = await self.lookup(None, retry, repair, *fallback)
                self.assertEqual((reply["text"], reply["engine"]), ("", status))
        rejected, _ = await self.lookup(None, retry, '{"follow_up":"A pool is included."}', "NO", DECLINE)
        self.assertEqual((rejected["text"], rejected["engine"]), ("", "web_verification_failed"))

    async def test_unavailable_clarification_writer_or_reviewer_is_a_model_error(self):
        for responses in ([None], ['{"question":"Which dates?"}', "  "]):
            with self.subTest(responses=responses):
                result, _ = await self.lookup(draft(HARBOUR), "NO", draft(QUOTED), "NO", *responses)
                self.assertEqual((result["engine"], result["text"]), ("model_unavailable", ""))

    async def test_final_model_timeout_is_distinct_from_a_rejected_answer(self):
        result, _ = await self.lookup(None, None)
        self.assertEqual((result["engine"], result["text"]), ("model_unavailable", ""))
        recovered, _ = await self.lookup(None, draft(QUOTED), "YES")
        self.assertEqual(recovered["engine"], "web_lookup")

    async def test_exact_quote_does_not_override_a_negative_or_missing_verdict(self):
        for verdict in ("NO", "uncertain", None):
            with self.subTest(verdict=verdict), self.assertLogs("nex.conversation.web_citations") as log:
                fallback = [DECLINE] if verdict else []
                result, _ = await self.lookup(draft(HARBOUR), "NO", draft(QUOTED), verdict, *fallback)
                status = "model_unavailable" if verdict is None else "web_verification_failed"
                self.assertEqual((result["engine"], result["text"]), (status, ""))
                reason = "rejected" if verdict == "NO" else "invalid_verdict"
                self.assertEqual(log.records[-1].getMessage(), f"Web review failed coverage=shortlist reason={reason}")
