"""Exercise model-directed public lookups without an explicit search command."""

import asyncio
import json
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from conversation_fixtures import model, unlock
from nex.conversation.catalog import INSTRUCTIONS
from nex.conversation.reply import compose
from nex.conversation.reply_instructions import WEB_ONLY, WRITE
from nex.conversation.routing_prompt import ROUTE_HEADER, WEB_FOLLOW_UP, WEB_GUIDANCE
from nex.conversation.sync import make_turn
from nex.conversation.thinking import DECIDE, WEB_REVIEW
from nex.conversation.tools import Evidence
from nex.conversation.web_citations import web_draft
from nex.conversation.web_planning import PLAN_WEB
from nex.privacy import public
from nex.privacy.chat_history import ChatFollowups
from nex.store import Store
from nex.web_grounding import VERIFY_WEB
from nex.web_html import Page
from nex.web_transport import WebReadError


class ImplicitWebTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(self.enterContext(TemporaryDirectory()), 0, 2**20)
        self.session = unlock(self.store)
        self.assistant = Mock(store=self.store, settings=None)
        self.followups = ChatFollowups()
        self.calls = []
        self.lookup = self.enterContext(patch("nex.web_answers.lookup"))
        self.page = Page("Orchard guide", "https://example.org/orchard", "Orchard II has 6 distinct endings.")
        self.lookup.return_value = [self.page]

    def ask(self, question, *, route="web", query="Orchard II endings", draft="There are 6 endings. [1]"):
        decision = json.dumps({"capabilities": [route], "language": "en"})
        base = model([{"name": "web", "query": query}], goal_intent=decision, compose=draft)

        def generate(messages, *args, **kwargs):
            prompt = messages[0]["content"]
            self.calls.append((prompt, json.loads(messages[1]["content"])))
            if prompt == DECIDE:
                return '{"work":"direct","time_basis":"supplied"}'
            return base(messages, *args, **kwargs)

        self.assistant.generate_conversation.side_effect = generate
        return public.chat(self.assistant, str(uuid4()), "mac", question, "en", "America/Vancouver",
                           session=self.session, followups=self.followups, thinking_mode="auto", agent_loop=True)

    def payload(self, prefix):
        data, = [body for prompt, body in self.calls if prompt.startswith(prefix)]
        return data

    def test_question_and_detail_reach_search_writer_and_verifier(self):
        for question in ("How many endings does Orchard II have?", "Does Orchard II have multiple endings?"):
            with self.subTest(question=question):
                self.calls.clear()
                result = self.ask(question)
                self.assertEqual(self.payload(ROUTE_HEADER)["latest_message"], question)
                self.assertIn(WEB_GUIDANCE, self.calls[0][0])
                self.assertEqual(self.payload(PLAN_WEB)["question"], question)
                self.assertEqual(self.lookup.call_args.args[0].terms, "Orchard II endings")
                page, = self.payload(WEB_ONLY)["tools"]["web"]
                self.assertEqual(page["excerpt"], self.page.text)
                verification = self.payload(VERIFY_WEB)
                self.assertEqual(verification["cited_pages"], [page])
                self.assertEqual(list(verification)[-2:], ["question", "reply"])
                self.assertEqual((verification["question"], verification["reply"]), (question, result["text"]))
                self.assertEqual(result["engine"], "web_lookup")
                self.assertEqual(self.store.source(result["sources"][0])["web_title"], self.page.title)

    def test_reference_resolved_by_model_after_ordinary_conversation(self):
        self.ask("I'm playing Orchard II.", route="answer", draft="What part are you on?")
        self.lookup.assert_not_called()
        self.calls.clear()
        self.ask("How many endings does it have?")
        self.assertEqual(self.payload(PLAN_WEB)["history"][0]["content"], "I'm playing Orchard II.")
        self.assertEqual(self.lookup.call_args.args[0].terms, "Orchard II endings")

    def test_more_detail_uses_new_evidence_and_a_rewrite_can_stay_offline(self):
        self.ask("How many endings does Orchard II have?")
        self.calls.clear()
        guide = Page("Route guide", "https://example.org/routes", "The river and forest paths are two of the endings.")
        self.lookup.return_value = [guide]
        answer = self.ask("What are those?", query="Orchard II ending paths",
                          draft="Two examples are the river and forest paths. [1]")
        self.assertIn(WEB_FOLLOW_UP, self.calls[0][0])
        self.assertEqual(self.payload(PLAN_WEB)["question"], "What are those?")
        verification = self.payload(VERIFY_WEB)
        self.assertIn("Orchard II", verification["reference_context"][0]["content"])
        self.assertEqual(verification["cited_pages"][0]["excerpt"], guide.text)
        self.assertEqual(verification["reply"], answer["text"])
        self.calls.clear()
        self.lookup.reset_mock()
        self.ask("Shorten that.", route="answer", draft="River and forest paths.")
        self.assertIn(WEB_FOLLOW_UP, self.calls[0][0])
        self.lookup.assert_not_called()

    def test_voice_keeps_verified_sources_in_transcript_and_speaks_only_the_answer(self):
        question = "Does Orchard II have more than one ending?"
        generate = model([{"name": "web", "query": "Orchard II endings"}], compose="It has 6 endings. [1]",
                         goal_intent='{"capabilities":["web"],"language":"en"}')
        self.assistant.generate_conversation = generate
        emit = Mock()
        reply = public.answer(self.assistant, self.store.privacy, str(uuid4()), "iphone", question,
                              "en", "UTC", spoken=True, emit=emit)
        route = generate.call_args_list[0].args[0]
        self.assertIn(WEB_GUIDANCE, route[0]["content"])
        self.assertEqual(json.loads(route[1]["content"])["latest_message"], question)
        self.assertTrue(reply["sources"])
        self.assertEqual(reply["text"], "It has 6 endings. [1]")
        emit.assert_called_once_with("It has 6 endings.", "en")

    def test_fallback_planner_gets_same_guidance_and_returns_failure_to_writer(self):
        self.lookup.side_effect = WebReadError("Test provider timed out")
        question = "How many endings does Orchard II have?"
        result = self.ask(question, route="unsupported", draft="I couldn't verify the count.")
        self.assertIn(WEB_GUIDANCE, INSTRUCTIONS)
        self.assertEqual(self.payload(INSTRUCTIONS)["question"], question)
        self.assertEqual(self.payload(WRITE)["tools"]["web"], {"unavailable": "Test provider timed out"})
        self.assertEqual(result["sources"], [])
        self.assertEqual(result["text"], "I couldn't verify the count.")

    def test_unverified_number_cannot_replace_missing_evidence(self):
        result = self.ask("How many endings does Orchard II have?", draft="It has 25 endings. [1]")
        self.assertEqual((result["engine"], result["text"]), ("web_verification_failed", ""))

    def test_structured_sources_are_attached_before_verification(self):
        draft = json.dumps({"claims": [{"page": 1, "sentence": "Orchard II has 6 endings."}]})
        result = self.ask("How many endings does Orchard II have?", draft=draft)
        self.assertEqual(result["text"], "Orchard II has 6 endings. [1]")
        self.assertEqual(self.payload(VERIFY_WEB)["reply"], result["text"])

    def test_draft_can_only_reference_shown_pages_by_original_number(self):
        data = {"tools": {"web": [{"number": 8, "excerpt": "The guide lists 6 endings."}]}}
        for number, sentence in ((1, "Incorrect page."), (8, "Another claim [2]."), (True, "Invalid ID.")):
            draft = {"claims": [{"page": number, "sentence": sentence}]}
            generate = AsyncMock(return_value=json.dumps(draft))
            self.assertIsNone(asyncio.run(web_draft(WEB_ONLY, data, generate, 80)))
            schema = generate.await_args.args[0].response_format["json_schema"]["schema"]
            fields = schema["properties"]["claims"]["items"]["properties"]
            self.assertEqual(fields["page"]["enum"], [8])

    def test_web_retry_discards_unverified_analysis_and_retains_cited_passages(self):
        turn = make_turn(str(uuid4()), "mac", "How many endings does Orchard II have?", "en", "UTC",
                         thinking_mode="auto")
        pages = [{"number": 1, "title": "Orchard II", "excerpt": "6 endings including 2 variants. " * 30},
                 {"number": 2, "title": "Orchard II guide", "excerpt": "4 main endings. " * 52}]
        evidence = {"web": Evidence(pages, ["guide", "other"], "web_lookup")}
        corrected = "One guide counts 6 including variants. [1] The other counts 4 main endings. [2]"
        generate = AsyncMock(side_effect=['{"work":"synthesize","time_basis":"supplied"}',
                                          "The total is 8.", "8 endings. [1]", corrected, "YES"])
        result = asyncio.run(compose(turn, evidence, generate))
        self.assertEqual(result, corrected)
        self.calls = [(call.args[0][0]["content"], json.loads(call.args[0][1]["content"]))
                      for call in generate.await_args_list]
        self.assertLess(len(str(self.payload(DECIDE)["tools"]["web"])), len(str(pages)))
        self.assertEqual(self.payload(WEB_REVIEW)["tools"]["web"], pages)
        first, retry = [data for prompt, data in self.calls if prompt.startswith(WEB_ONLY)]
        self.assertIn("working_brief", first)
        self.assertNotIn("working_brief", retry)
        self.assertEqual(retry["tools"]["web"], pages)
        self.assertEqual(self.payload(VERIFY_WEB)["cited_pages"], pages)

    def test_rejected_draft_gets_a_short_structured_retry_before_quote_repair(self):
        turn = make_turn(str(uuid4()), "mac", "How many endings does Orchard II have?", "en", "UTC")
        page = {"number": 1, "title": self.page.title, "excerpt": self.page.text}
        evidence = {"web": Evidence([page], ["guide"], "web_lookup")}
        claim = {"page": 1, "sentence": "The guide counts 6 distinct endings."}
        answer = json.dumps({"claims": [claim]})
        quoted = json.dumps({"claims": [claim | {"quotation": "6 distinct endings"}]})
        for retry, repair in ((answer, []), ('{"claims":[]}', [quoted])):
            with self.subTest(retry=retry):
                generate = AsyncMock(side_effect=["6 chapters. [1]", "NO", retry, *repair, "YES"])
                result = asyncio.run(compose(turn, evidence, generate))
                self.assertEqual(result, "The guide counts 6 distinct endings. [1]")
                messages = generate.await_args_list[2].args[0]
                schema = messages.response_format["json_schema"]["schema"]
                self.assertEqual(schema["properties"]["claims"]["maxItems"], 1)
                if repair:
                    final = generate.await_args_list[3].args[0].response_format["json_schema"]["schema"]
                    self.assertEqual(final["properties"]["claims"]["maxItems"], 1)
                self.assertEqual(json.loads(generate.await_args.args[0][1]["content"])["reply"], result)
