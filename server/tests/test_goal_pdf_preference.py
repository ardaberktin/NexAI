import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch
from uuid import uuid4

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

    def test_worker_publishes_inline_after_removal_from_an_original_pdf_task(self):
        goal = self.save()
        disabled = self.goals.set_pdf_format(goal["id"], goal["revision"], None)
        self.assertEqual(disabled["revision"], goal["revision"] + 1)
        self.assertEqual(self.goals.set_pdf_format(goal["id"], disabled["revision"], None), disabled)
        self.generate.side_effect = ['{"sources":["none"]}', 'Four samples passed.', '{}']
        self.goals.run(self.due)
        plan, write, _progress = self.generate.call_args_list
        self.assertNotIn('"create_pdf"', json.dumps(plan.args[0].response_format))
        self.assertIs(json.loads(write.args[0][1]["content"])["pdf_attachments_enabled"], False)
        message, = chat_history(self.store)
        self.assertEqual((message["goal_id"], message["text"]), (goal["id"], "Four samples passed."))
        self.assertNotIn("pdf_attachment", message)
        self.assertEqual([item["kind"] for item in artifacts(self.store, goal["id"])], ["goal"])

        # Previously prepared plans are also subject to the current delivery preference.
        self.generate.side_effect = ['Four more samples passed.', '{}']
        with patch("nex.mcp.goal_writes.GoalWrites.plan", return_value=[{"name": "create_pdf"}]):
            self.goals.run(self.due + timedelta(days=1))
        self.assertEqual([item["kind"] for item in artifacts(self.store, goal["id"])], ["goal", "goal"])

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
