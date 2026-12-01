import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from nex.conversation.goal_delivery_scope import inline_delivery_only
from nex.goal_inline_report import inline_context
from nex.goals import Goals
from nex.store import Store
from nex.workspace_content import artifacts, chat_history


class GoalPDFPreferenceTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.store = Store(self.root, 0, 2**20)
        self.generate = Mock()
        self.goals = Goals(self.store, generate=self.generate)
        self.now = datetime(2026, 11, 26, 12, tzinfo=UTC)
        self.due = self.now + timedelta(hours=1)

    def save(self):
        return self.goals.save(str(uuid4()), {
            "prompt": "Send a PDF of the inspection result. Four samples passed.", "zone": "UTC",
            "frequency_minutes": 1440, "scheduled_at": self.due.isoformat(),
        }, anchor=self.now)

    def test_saved_pdf_copy_gives_the_report_writer_the_actual_delivery_format(self):
        goal = self.save()
        self.goals.set_pdf_format(goal["id"], goal["revision"], "Attach the full report.")
        self.generate.side_effect = ['{"sources":["create_pdf"]}', '{"tools":[{"name":"create_pdf"}]}',
                                     "Four samples passed.", "{}"]
        self.goals.run(self.due)
        write = self.generate.call_args_list[2].args[0]
        data = json.loads(write[1]["content"])
        self.assertEqual(data["delivery"], {"format": "PDF", "content_source": "this report", "renderer": "Nex"})
        self.assertEqual(data["goal"], goal["prompt"])
        self.assertEqual(self.goals.detail(goal["id"])["latest"], "Four samples passed.")

    def test_worker_publishes_inline_after_removal_from_an_original_pdf_task(self):
        goal = self.save()
        disabled = self.goals.set_pdf_format(goal["id"], goal["revision"], None)
        self.assertEqual(disabled["revision"], goal["revision"] + 1)
        self.assertEqual(self.goals.set_pdf_format(goal["id"], disabled["revision"], None), disabled)
        brief = '{"report_subject":"Inspection","content_requirements":[],"supplied_facts":["Four samples passed."]}'
        self.generate.side_effect = ['{"sources":["none"]}', brief, 'Four samples passed.', '{}']
        self.goals.run(self.due)
        plan, extraction, write, _progress = self.generate.call_args_list
        self.assertNotIn('"create_pdf"', json.dumps(plan.args[0].response_format))
        self.assertEqual(json.loads(extraction.args[0][1]["content"]), {"saved_brief": goal["prompt"]})
        writer = json.loads(write.args[0][1]["content"])
        self.assertEqual(writer["delivery"], "inline message")
        self.assertEqual(writer["evidence"]["facts_from_owner"], ["Four samples passed."])
        message, = chat_history(self.store)
        self.assertEqual((message["goal_id"], message["text"]), (goal["id"], "Four samples passed."))
        self.assertNotIn("pdf_attachment", message)
        self.assertEqual([item["kind"] for item in artifacts(self.store, goal["id"])], ["goal"])

        # Previously prepared plans are also subject to the current delivery preference.
        self.generate.side_effect = [brief, 'Four more samples passed.', '{}']
        with patch("nex.mcp.goal_writes.GoalWrites.plan", return_value=[{"name": "create_pdf"}]):
            self.goals.run(self.due + timedelta(days=1))
        self.assertEqual([item["kind"] for item in artifacts(self.store, goal["id"])], ["goal", "goal"])

    def test_inline_context_preserves_provider_evidence_and_rejects_unquoted_facts(self):
        evidence = {"archive": "The last inspection recorded three samples."}
        context = {"goal": "Report on samples.", "original_request": "I counted four samples.",
                   "evidence": evidence, "current_action_receipts": []}
        guessed = '{"report_subject":"Sample counts","content_requirements":[],"supplied_facts":["Ten samples passed."]}'
        self.assertIsNone(inline_context(Mock(return_value=guessed), context))
        verified = '{"report_subject":"Sample counts","content_requirements":[],"supplied_facts":["I counted four samples."]}'
        writer = inline_context(Mock(side_effect=[guessed, verified]), context)
        self.assertEqual(writer["evidence"], evidence | {"facts_from_owner": ["I counted four samples."]})
        self.assertEqual(writer["current_action_receipts"], [])
        self.assertEqual(context["evidence"], evidence)
        self.assertNotIn("facts_from_owner", evidence)

    def test_upgrade_recovers_explicit_removals_and_preserves_other_goals(self):
        removed, enabled, original = (self.save() for _ in range(3))
        self.goals.set_pdf_format(removed["id"], removed["revision"], "Use one column.")
        disabled = self.goals.set_pdf_format(removed["id"], removed["revision"] + 1, None)
        self.goals.set_pdf_format(enabled["id"], enabled["revision"], "Use two columns.")
        with self.store.connect() as db:
            db.execute("ALTER TABLE goals DROP COLUMN pdf_disabled")

        upgraded = Store(self.root, 0, 2**20)
        with upgraded.connect() as db:
            flags = dict(db.execute("SELECT id,pdf_disabled FROM goals"))
        self.assertEqual(flags, {removed["id"]: 1, enabled["id"]: 0, original["id"]: 0})
        restored = Goals(upgraded).set_pdf_format(removed["id"], disabled["revision"], "Attach a PDF again.")
        self.assertEqual(restored["next_run"], removed["next_run"])
        with upgraded.connect() as db:
            self.assertEqual(Goals.find(db, removed["id"])["pdf_disabled"], 0)


class GoalDeliveryScopeTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_a_complete_delivery_change_can_bypass_the_field_editor(self):
        for decision in ('{"choice":"A"}', '{"choice":"C"}', '{"choice":"D"}', None):
            generate = AsyncMock(return_value=decision)
            self.assertFalse(await inline_delivery_only("Keep the document and change its time.", generate))
            generate.assert_awaited_once()
        for schedule in ('{"schedule":"NEW"}', '{}', None):
            generate = AsyncMock(side_effect=['{"choice":"B"}', schedule])
            self.assertFalse(await inline_delivery_only("Move it to Sundays and send it in the message.", generate))
