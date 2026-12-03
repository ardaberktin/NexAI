"""Follow a delivered briefing through the authenticated Chat endpoint."""

import json
import unittest
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

from conversation_fixtures import model
from nex.conversation.goal_reply_grounding import (
    DELIVERY,
    EXTRACT,
    SUPPORT,
    grounded_goal_reply,
    unsupported_claims,
)
from nex.conversation.public_dialogue import FOLLOW_UP, PUBLIC
from nex.conversation.reply import WRITE
from nex.conversation.reply_instructions import DELIVER_GOAL_REPLY
from nex.conversation.routing_prompt import ROUTE_HEADER, SAVED_ACTION
from nex.conversation.thinking import DECIDE
from nex.goals import Goals
from nex.privacy.goal_update_context import FULFILL, REFERENCE
from nex.privacy.requests import inbox
from nex.store import now
from test_hosted_accounts import HostedAccountFixture


class GoalUpdateReplyTests(HostedAccountFixture):
    def setUp(self):
        super().setUp()
        self.login = self.register_device("iphone")
        self.token = self.login["token"]
        self.workspace = self.unlock(self.login)
        self.store = self.host.owner.store
        goal = str(uuid4())
        Goals(self.store).save(goal, {"prompt": "Review my morning.", "frequency_minutes": 0, "zone": "UTC"})
        self.update = "The filing deadline falls during the design review. Would a preparation checklist help?"
        self.delivered_at = now()
        with self.store.connect() as db:
            self.activity = Goals.record(db, goal, self.delivered_at, "Goal update", self.update, artifact=True)
        self.other_model = model([])
        self.calls = []
        self.drafts = []
        self.delivery = []
        self.work = "direct"
        self.reference = "answer_in_chat"
        self.briefing_quote = "Would a preparation checklist help?"
        self.host.owner.assistant.generate_conversation = Mock(side_effect=self.generate)

    def generate(self, messages, *_args, **_options):
        prompt = messages[0]["content"]
        data = json.loads(messages[1]["content"])
        self.calls.append((prompt, data))
        if prompt == REFERENCE:
            return json.dumps({"briefing_quote": self.briefing_quote}) if self.reference != "unknown" else "{}"
        if prompt == FULFILL:
            method = {"answer_in_chat": "compose", "use_tools": "lookup"}.get(self.reference)
            return json.dumps({"method": method})
        if prompt.startswith(ROUTE_HEADER):
            return '{"capabilities":["answer"],"language":"en"}'
        if prompt == DECIDE:
            return json.dumps({"work": self.work, "time_basis": "supplied"})
        if prompt.startswith(DELIVER_GOAL_REPLY):
            return self.drafts.pop(0) if self.drafts else "Model-generated checklist."
        if prompt == DELIVERY:
            return json.dumps({"result": self.delivery.pop(0) if self.delivery else "delivered"})
        if prompt == EXTRACT:
            clause = "The files have been submitted."
            return json.dumps({"claims": [clause] if clause in data["proposed_reply"] else []})
        if prompt == SUPPORT:
            return json.dumps({"source_state": "pending", "quote": None})
        if prompt.startswith((WRITE, PUBLIC, FOLLOW_UP)):
            return "Model-generated checklist." if "goal_update" in data else "Independent answer."
        return self.other_model(messages, *_args, **_options)

    def send(self, question, *, workspace=True, status=200, **fields):
        data = {"id": str(uuid4()), "text": question, "language": "en", "after_goal_update": self.activity, **fields}
        return self.request("POST", "chat", self.token, body=data, workspace=self.workspace if workspace else None,
                            status=status)

    def test_accepting_an_offer_uses_the_delivered_update_and_private_writer(self):
        for question in ("Yes, please.", "Could you put that checklist together?"):
            with self.subTest(question=question):
                self.calls.clear()
                result = self.send(question, thinking_mode="auto")
                self.assertEqual(result["engine"], "private_request")
                self.assertTrue(any(prompt == DECIDE for prompt, _ in self.calls))
                self.assertFalse(any(prompt == SAVED_ACTION or prompt.startswith(ROUTE_HEADER)
                                     for prompt, _ in self.calls))
                writer = next(data for prompt, data in self.calls if prompt.startswith(DELIVER_GOAL_REPLY))
                self.assertEqual((writer["question"], writer["briefing"]), (question, self.update))
                self.assertEqual(writer["requested_work"], {"user_request": question,
                                                            "briefing_excerpt": self.briefing_quote})
                self.assertEqual(inbox(self.store.privacy)["items"][0]["answer"], "Model-generated checklist.")
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM public_chat").fetchone()[0], 0)

    def test_follow_up_requiring_tools_keeps_the_briefing_in_the_tool_decision(self):
        self.reference = "use_tools"
        self.briefing_quote = "design review"
        result = self.send("Can you look up whether that meeting has moved?")
        self.assertEqual(result["engine"], "private_request")
        saved = next(data for prompt, data in self.calls if prompt == SAVED_ACTION)
        self.assertEqual(saved["preceding_briefing"], self.update)
        full = next(data for prompt, data in self.calls if prompt.startswith(ROUTE_HEADER) and prompt != SAVED_ACTION)
        self.assertEqual(full["goal_update"]["text"], self.update)

    def test_thinking_drafts_the_requested_item_and_repairs_a_recap_from_the_original_offer(self):
        self.work = "synthesize"
        self.drafts = ["Private draft.", "Recap of the meeting.", "A usable filing checklist."]
        self.delivery = ["missing", "delivered"]
        self.send("Please put that together.", thinking_mode="auto")
        writers = [data for prompt, data in self.calls if prompt.startswith(DELIVER_GOAL_REPLY)]
        self.assertEqual(writers[1]["draft_for_review"], "Private draft.")
        self.assertNotIn("draft_for_review", writers[2])
        self.assertEqual(writers[2]["requested_work"]["briefing_excerpt"], self.briefing_quote)
        self.assertEqual(inbox(self.store.privacy)["items"][0]["answer"], "A usable filing checklist.")

    def test_two_replies_that_omit_the_requested_work_are_withheld(self):
        self.delivery = ["missing", "missing"]
        self.send("Please make the checklist.")
        self.assertIsNone(inbox(self.store.privacy)["items"][0]["answer"])

    def test_draft_cannot_present_a_due_task_as_completed(self):
        self.drafts = ["Hi team, The files have been submitted.", "Hi team, could you confirm the filing status?"]
        self.send("Please draft the note.")
        answer = inbox(self.store.privacy)["items"][0]["answer"]
        self.assertEqual(answer, "Hi team, could you confirm the filing status?")
        review = next(data for prompt, data in self.calls if prompt == SUPPORT)
        self.assertIn(self.update, review["source_messages"])
        self.assertNotIn(review["claim"], review["source_messages"])

    def test_repeated_unsupported_completion_does_not_reach_the_private_answer(self):
        self.drafts = ["The files have been submitted."] * 2
        self.send("Draft that status update.")
        self.assertNotIn("The files have been submitted.", str(inbox(self.store.privacy)["items"]))

    def test_new_subject_and_locked_requests_keep_the_update_out_of_the_answer(self):
        self.reference = "independent"
        self.briefing_quote = None
        self.assertEqual(self.send("What makes glass transparent?")["text"], "Independent answer.")
        self.assertNotIn(self.update, json.dumps(self.calls[1:]))
        self.calls.clear()
        self.send("Explain clouds.", workspace=False, status=403)
        self.assertEqual(self.calls, [])

    def test_unavailable_reference_decision_returns_status_without_an_answer(self):
        self.reference = "unknown"
        result = self.send("Please do.")
        self.assertEqual((result["engine"], result["text"]), ("model_unavailable", ""))

    def test_related_request_requires_a_reference_present_in_the_delivered_briefing(self):
        for quote in ("", "The gemstone exhibit opens tomorrow."):
            with self.subTest(quote=quote):
                self.briefing_quote = quote
                result = self.send("What gives those stones their color?")
                self.assertEqual((result["engine"], result["text"]), ("model_unavailable", ""))
        self.assertEqual(inbox(self.store.privacy)["items"], [])

    def test_missing_fulfillment_decision_cannot_disclose_an_update_in_a_public_reply(self):
        self.reference = "invalid_method"
        result = self.send("What time does it start?")
        self.assertEqual((result["engine"], result["text"]), ("model_unavailable", ""))
        self.assertEqual([prompt for prompt, _ in self.calls], [REFERENCE, FULFILL])


class GoalReplyEvidenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_unreadable_first_verification_can_recover_with_a_verified_revision(self):
        generate = AsyncMock(side_effect=["{}", '{"claims":[]}'])
        revise = AsyncMock(return_value="Could you confirm the filing status?")
        data = {"briefing": "The filing is due today.", "question": "Draft a note.", "history": []}
        self.assertEqual(await grounded_goal_reply("First draft.", data, generate, revise), revise.return_value)

    async def test_confirmed_status_requires_an_actual_source_quote(self):
        claim = "The package was delivered."
        source = "The courier confirmed delivery at 16:00."
        for quote, expected in ((source, []), ("A different delivery receipt.", [claim])):
            generate = AsyncMock(side_effect=[json.dumps({"claims": [claim]}),
                                              json.dumps({"source_state": "confirmed", "quote": quote}),
                                              json.dumps({"support": "explicit"})])
            self.assertEqual(await unsupported_claims(claim, [source], generate), expected)

    async def test_agreeing_to_a_draft_is_not_evidence_of_progress_on_the_task(self):
        claim = "We are finalizing the files."
        acceptance = "Please put that message together."
        generate = AsyncMock(side_effect=[json.dumps({"claims": [claim]}),
                                          json.dumps({"source_state": "confirmed", "quote": acceptance}),
                                          json.dumps({"support": "insufficient"})])
        self.assertEqual(await unsupported_claims(claim, [acceptance], generate), [claim])
        check = json.loads(generate.await_args.args[0][1]["content"])
        self.assertEqual(check, {"source_quotation": acceptance, "draft_claim": claim})
