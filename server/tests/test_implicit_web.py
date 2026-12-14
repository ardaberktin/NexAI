"""Exercise model-directed public lookups without an explicit search command."""

import json
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from uuid import uuid4

from conversation_fixtures import model, unlock
from nex.conversation.catalog import INSTRUCTIONS
from nex.conversation.reply import WRITE
from nex.conversation.routing_prompt import ROUTE_HEADER, WEB_GUIDANCE
from nex.conversation.thinking import DECIDE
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
                page, = self.payload(WRITE)["tools"]["web"]
                self.assertEqual(page["excerpt"], self.page.text)
                self.assertEqual(self.payload(VERIFY_WEB)["cited_pages"], [page])
                self.assertEqual(result["engine"], "web_lookup")
                self.assertEqual(self.store.source(result["sources"][0])["web_title"], self.page.title)

    def test_reference_resolved_by_model_after_ordinary_conversation(self):
        self.ask("I'm playing Orchard II.", route="answer", draft="What part are you on?")
        self.lookup.assert_not_called()
        self.calls.clear()
        self.ask("How many endings does it have?")
        self.assertEqual(self.payload(PLAN_WEB)["history"][0]["content"], "I'm playing Orchard II.")
        self.assertEqual(self.lookup.call_args.args[0].terms, "Orchard II endings")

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
