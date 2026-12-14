"""Trace the requested reasoning mode through real Chat storage and model boundaries."""

import json
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import Mock
from uuid import uuid4

from conversation_fixtures import model, unlock
from nex.conversation.clock import CLOCK_FIELDS
from nex.conversation.public_dialogue import FOLLOW_UP, PUBLIC
from nex.conversation.reply import WRITE
from nex.conversation.routing_prompt import ROUTE_HEADER
from nex.conversation.thinking import DECIDE, REVIEW
from nex.model_context import thinking_options
from nex.privacy import public, requests
from nex.privacy.chat_history import ChatFollowups
from nex.store import Store


class ChatThinkingTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(self.enterContext(TemporaryDirectory()), 0, 2**20)
        self.session = unlock(self.store)
        self.history = ChatFollowups()
        self.assistant = Mock(store=self.store, settings=None)
        self.assistant.generate_conversation.side_effect = self.generate
        self.other_model = model([])
        self.calls = []
        self.decision = "direct"
        self.time_basis = "supplied"
        self.brief = "The appointment and the deadline overlap."
        self.answer = "Model-written answer."

    def generate(self, messages, *_args, **_kwargs):
        prompt = messages[0]["content"]
        self.calls.append((prompt, json.loads(messages[1]["content"]), thinking_options(messages, 800)))
        if prompt.startswith(ROUTE_HEADER):
            return '{"capabilities":["answer"],"language":"en"}'
        if prompt == DECIDE:
            return json.dumps({"work": self.decision, "time_basis": self.time_basis})
        if prompt == REVIEW:
            return self.brief
        if prompt.startswith((WRITE, PUBLIC, FOLLOW_UP)):
            return self.answer
        return self.other_model(messages, *_args, **_kwargs)

    def ask(self, text, mode, *, identifier=None, **options):
        return public.chat(self.assistant, identifier or str(uuid4()), "mac", text, "en", "UTC",
                           thinking_mode=mode, followups=self.history, **options)

    def test_auto_uses_the_model_decision_for_actual_request_and_history(self):
        for request, work in (("Which appointment is first?", "direct"),
                              ("Do the two fit together?", "plan"),
                              ("How would those times work together?", "compare")):
            with self.subTest(request=request):
                self.calls.clear()
                self.decision = work
                reply = self.ask(request, "auto", session=self.session)
                self.assertEqual(reply["text"], self.answer)
                decision, = [data for prompt, data, _ in self.calls if prompt == DECIDE]
                self.assertEqual(decision["question"], request)
                notes = [options for prompt, _, options in self.calls if prompt == REVIEW]
                self.assertEqual(bool(notes), work != "direct")
                _, writer, options = next(call for call in self.calls if call[0].startswith((WRITE, PUBLIC, FOLLOW_UP)))
                self.assertFalse(options["chat_template_kwargs"]["enable_thinking"])
                if notes:
                    self.assertTrue(notes[0]["chat_template_kwargs"]["enable_thinking"])
                    self.assertTrue(decision["history"])
                    self.assertEqual(writer["working_brief"], self.brief)
                else:
                    self.assertNotIn("working_brief", writer)
                self.assertTrue(CLOCK_FIELDS.isdisjoint(writer))
                self.assertNotIn(self.brief, json.dumps(reply))

    def test_direct_answers_only_receive_the_clock_fields_selected_by_the_model(self):
        zone = "America/Cambridge_Bay"
        sample = {"unix_seconds": 1797233040, "utc_offset_seconds": -25200, "time_zone": zone}
        cases = (("hello how are you", "supplied"), ("How are you doing today?", "supplied"),
                 ("Which city am I in?", "supplied"), ("What time is it?", "time_only"),
                 ("What's today's date?", "date_only"), ("How long until 2 AM?", "device_clock"),
                 ("What is the configured time zone?", "device_zone"))
        for question, basis in cases:
            with self.subTest(question=question):
                self.calls.clear()
                self.time_basis = basis
                self.answer = f"Response to {question}"
                result = self.ask(question, "auto", device_clock=sample, session=self.session)
                self.assertEqual(result["text"], self.answer)
                decision, = [data for prompt, data, _ in self.calls if prompt == DECIDE]
                self.assertEqual(self.calls[0][1]["local_time_zone"], zone)
                self.assertTrue(CLOCK_FIELDS.isdisjoint(decision))
                self.assertEqual(decision["question"], question)
                _, writer, _ = self.calls[-1]
                self.assertEqual(writer["question"], question)
                self.assertEqual(writer.get("local_time_zone"), zone if basis == "device_zone" else None)
                if basis == "supplied":
                    self.assertTrue(CLOCK_FIELDS.isdisjoint(writer))
                elif basis == "date_only":
                    self.assertEqual(CLOCK_FIELDS.intersection(writer), {"local_date"})
                    self.assertEqual(writer["local_date"], "2026-12-14")
                else:
                    self.assertEqual(writer["local_time_display"], "12:24 AM")
                    if basis == "time_only":
                        self.assertEqual(CLOCK_FIELDS.intersection(writer), {"local_time_display"})

    def test_explicit_modes_and_legacy_clients(self):
        for mode in ("on", "off", None):
            with self.subTest(mode=mode):
                self.calls.clear()
                self.ask("Explain my options.", mode)
                self.assertEqual(any(prompt == DECIDE for prompt, _, _ in self.calls), mode == "on")
                self.assertEqual(any(prompt == REVIEW for prompt, _, _ in self.calls), mode == "on")
        with self.assertRaises(ValueError):
            self.ask("Explain.", "sometimes")

    def test_live_clock_reaches_the_review_when_the_model_needs_it(self):
        self.time_basis = "device_clock"
        self.decision = "plan"
        self.ask("Which preparations still fit before my appointment today?", "auto", session=self.session)
        review, = [data for prompt, data, _ in self.calls if prompt == REVIEW]
        self.assertEqual(review["local_time"], next(data["local_time"] for prompt, data, _ in self.calls
                                                     if prompt.startswith((WRITE, PUBLIC, FOLLOW_UP))))

    def test_private_approval_uses_the_original_mode_and_never_publishes_the_brief(self):
        identifier = str(uuid4())
        self.ask("Review these alternatives.", "on", identifier=identifier, force=True)
        self.assertFalse(any(prompt == REVIEW for prompt, _, _ in self.calls))
        self.ask("Review these alternatives.", "off", identifier=identifier, session=self.session)
        self.assertTrue(any(prompt == REVIEW for prompt, _, _ in self.calls))
        self.assertEqual(requests.inbox(self.store.privacy)["items"][0]["answer"], self.answer)
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM public_chat").fetchone()[0], 0)

    def test_failed_model_review_has_status_and_retry_keeps_the_request_mode(self):
        identifier = str(uuid4())
        self.brief = None
        self.assertEqual(self.ask("Compare the deadlines.", "on", identifier=identifier)["engine"], "model_unavailable")
        self.brief = "A validated point for the writer."
        self.calls.clear()
        self.assertEqual(self.ask("Compare the deadlines.", "off", identifier=identifier)["text"], self.answer)
        self.assertTrue(any(prompt == REVIEW for prompt, _, _ in self.calls))
        self.calls.clear()
        self.ask("Compare the deadlines.", "auto", identifier=identifier)
        self.assertEqual(self.calls, [])
        self.decision = None
        result = self.ask("A new question.", "auto")
        self.assertEqual((result["engine"], result["text"]), ("model_unavailable", ""))
