import json
import tempfile
import unittest
from datetime import UTC, datetime
from unittest.mock import patch
from uuid import uuid4

from nex.accounts.agenda_timing import deadline_overlaps
from nex.goal_runner import run_prompt
from nex.goal_timing import CHECK, scheduled_overlaps
from nex.store import Store


class GoalTimingTests(unittest.TestCase):
    def setUp(self):
        self.events = [{"title": "Review", "start": "2026-12-02 23:30", "end": "2026-12-03 00:30"},
                       {"title": "Offsite", "start": "2026-12-03 (all day)", "end": "2026-12-04 (all day)"}]
        self.tasks = [{"title": "Submit files", "due": "2026-12-03 00:15"}]

    def test_only_actual_timed_overlaps_are_used_for_both_source_shapes(self):
        tasks = self.tasks + [{"title": "At meeting end", "due": "2026-12-03 00:30"},
                              {"title": "Date only", "due": "2026-12-03 (all day)"},
                              {"title": "Different day", "due": "2026-12-02 00:15"}]
        overlap, = deadline_overlaps(self.events, tasks)
        self.assertEqual(overlap["task"], "Submit files")
        self.assertEqual(overlap["meetings_in_progress_at_deadline"], self.events[:1])
        self.assertEqual(scheduled_overlaps({"calendar": self.events, "ticktick": tasks}), [overlap])
        self.assertEqual(scheduled_overlaps({"agenda": {"deadline_overlaps": [overlap]}}), [overlap])
        self.assertEqual(scheduled_overlaps({"calendar": "Calendar unavailable."}), [])

    def run_briefing(self, final_advice):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        store = Store(folder.name, 0, 2**20)
        goal = {"id": str(uuid4()), "prompt": "Brief me on my appointments and deadlines.", "zone": "UTC", "latest": ""}
        overlaps = deadline_overlaps(self.events, self.tasks)
        checks = []
        drafts = iter(["Finish before the meeting ends at 00:30.", "Submit before the 23:30 meeting starts."])
        extracted = iter([{"cutoff": "2026-12-03 00:30", "after": False}, final_advice])

        def generate(messages, _tokens):
            data = json.loads(messages[1]["content"])
            if messages[0]["content"] == CHECK:
                checks.append(data)
                return json.dumps(next(extracted))
            if "verification" in data:
                self.assertIn("meeting end", data["verification"]["issue"])
            return json.dumps({"update": next(drafts), "offer": ""})

        with (patch("nex.goal_runner.plan_for", return_value=[{"name": "agenda", "query": "today"}]),
              patch("nex.goal_runner.evidence_for", return_value={"deadline_overlaps": overlaps})):
            result = run_prompt(store, goal, datetime(2026, 12, 2, 19, tzinfo=UTC), generate, None)
        self.assertEqual(len(checks), 2)
        self.assertEqual(checks[0]["task_and_deadline"], overlaps[0])
        return result

    def test_scheduled_briefing_rechecks_revised_deadline_advice_before_delivery(self):
        for advice, on_time in (({"cutoff": "2026-12-02 23:30", "after": False}, True),
                                ({"cutoff": None, "after": False}, True),
                                ({"cutoff": "2026-12-03 00:15", "after": True}, False),
                                ({"cutoff": "2026-12-03 00:30", "after": False}, False), ({}, False)):
            with self.subTest(advice=advice):
                result = self.run_briefing(advice)
                if on_time:
                    self.assertIn("23:30", result.text)
                    self.assertIsNone(result.error)
                else:
                    self.assertEqual(result.text, "")
                    self.assertTrue(result.error)
