"""Resolve only obsolete access warnings from successful goal reads."""

import json
import tempfile
import unittest
from datetime import UTC, datetime
from unittest.mock import Mock, patch
from uuid import uuid4

from nex.goal_connections import reconcile, successful_reads
from nex.goals import Goals
from nex.store import Store


class GoalConnectionTests(unittest.TestCase):
    def test_successful_empty_read_removes_old_warning_before_composition_and_storage(self):
        for prompt in ("What is on my schedule today?", "Brief me on my daily commitments."):
            with self.subTest(prompt=prompt), tempfile.TemporaryDirectory() as folder:
                store = Store(folder, 0, 2**20)
                anchor = datetime(2026, 12, 14, 15, tzinfo=UTC)
                identifier = str(uuid4())
                generate = Mock(side_effect=[
                    '{"tools":[{"name":"agenda","query":"today"}]}',
                    json.dumps({"warnings": [
                        {"id": key, "service": "Google Calendar", "words": "Calendar"}
                        for key in ("report", "milestones_0", "scratchpad_0", "milestones_1")
                    ]}),
                    '{"update":"Calendar clear. Task list unavailable.","offer":""}', '{}',
                ])
                goals = Goals(store, generate=generate)
                goals.save(identifier, {"prompt": prompt, "scheduled_at": anchor.isoformat(),
                                        "zone": "UTC", "frequency_minutes": 1440}, anchor=anchor)
                blocker = {"title": "Waiting on a classmate", "status": "blocked"}
                state = {"milestones": [{"title": "Calendar offline", "status": "blocked"}, blocker],
                         "scratchpad": ["Fix the Calendar event feed.", "Keep the 9am baseline."]}
                with store.connect() as db:
                    db.execute("UPDATE goals SET plan_state=?,latest=? WHERE id=?",
                               (json.dumps(state), "Calendar unavailable", identifier))

                def read(_root, intent, *_):
                    return intent.provider, [], "" if intent.provider == "calendar" else "Task service unavailable"

                with patch("nex.accounts.agenda.prepare_account", side_effect=read):
                    goals.run(anchor)
                writer = json.loads(generate.call_args_list[2].args[0][-1]["content"])
                self.assertEqual(writer["goal"], prompt)
                self.assertEqual(writer["successful_reads"], {"calendar": "Google Calendar"})
                self.assertEqual(writer["evidence"]["agenda"]["unavailable_sources"], ["ticktick"])
                self.assertEqual(writer["previous_update"], "")
                cleaned = {"milestones": [blocker], "scratchpad": ["Keep the 9am baseline."]}
                self.assertEqual(writer["goal_state"], cleaned)
                self.assertEqual(goals.detail(identifier)["plan_state"], cleaned)

    def test_no_recovery_from_failures_skipped_reads_or_invalid_model_decisions(self):
        evidence = {"calendar": {"status": "unavailable"}, "agenda": {"unavailable_sources": ["ticktick"]}}
        self.assertEqual(successful_reads(evidence, {}), {})
        prior = {"scratchpad": ["Preserve this note."]}
        goal = {"plan_state": prior, "latest": ""}
        generate = Mock(return_value='{"warnings":[{"id":"scratchpad_0","service":"Gmail","words":"Gmail"}]}')
        self.assertEqual(reconcile(generate, goal, {}), (prior, ""))
        generate.assert_not_called()
        self.assertEqual(reconcile(generate, goal, {"gmail": "Gmail"}), (prior, ""))
