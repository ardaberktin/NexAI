"""Exercise progress through scheduled occurrences, edits and retries."""

import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch
from uuid import uuid4

from nex.goal_progress import GOAL_STATE_PROMPT, compare_observations
from nex.goal_runner import verify_web_update
from nex.goal_web_verification import public_links
from nex.goals import Goals
from nex.store import Store


class GoalProgressTests(unittest.TestCase):
    def test_citation_formatting_preserves_the_address_and_every_link_destination(self):
        source = "https://open.example/notice"
        schedule = "https://open.example/sessions_(winter)"
        unvisited = "https://other.example/program"
        self.assertEqual(public_links(f"*Source: {source}*\n\n**[Program]({schedule})**"), {source, schedule})
        self.assertEqual(public_links(f"See ({schedule})."), {schedule})
        self.assertEqual(public_links(f"![{source}]({unvisited})"), {source, unvisited})
        self.assertEqual(public_links(f"[Notice][n]\n\n[n]: {source}\n[extra]: {unvisited}"), {source, unvisited})
        self.assertEqual(public_links(f"`{unvisited}`\n\n```\n{source}\n```"), {source, unvisited})
        check = Mock(return_value="YES")
        evidence = {"web": [{"url": source, "text": "Room C14"}]}
        self.assertTrue(verify_web_update(check, {"goal": "Find the room"}, evidence, f"C14. *Source: {source}*"))
        check.reset_mock()
        self.assertFalse(verify_web_update(check, {"goal": "Find the room"}, evidence, f"[{source}]({unvisited})"))
        check.assert_not_called()

    def test_link_listed_in_a_source_can_be_reported_but_never_used_as_a_read_page(self):
        source, link = "https://gallery.example/", "https://gallery.example/tickets"
        evidence = {"web": [{"url": source, "text": f"Reserve seats at {link}."}]}
        check = Mock(return_value="YES")
        self.assertTrue(verify_web_update(check, {"goal": "Find the ticket link"}, evidence, f"Tickets: {link}"))
        payload = json.loads(check.call_args.args[0][-1]["content"])
        self.assertEqual(payload["links_visible_on_retrieved_pages"], {link: source})
        check.return_value = "NO"
        self.assertFalse(verify_web_update(check, {"goal": "Find prices"}, evidence, f"Tickets cost $45 per {link}"))
        check.reset_mock()
        self.assertFalse(verify_web_update(check, {"goal": "Find prices"}, evidence, "Visit https://unseen.example/"))
        check.assert_not_called()

    def test_web_comparison_keeps_values_attested_by_their_own_occurrence(self):
        saved = {"scratchpad": ["The old reading was amber."]}
        current = [{"text": "The current reading is blue."}]
        for old, new, valid in (("amber", "blue", True), ("blue", "amber", False), ("amber", "red", False)):
            pair = {"previous_value": old, "current_value": new}
            with self.subTest(pair=pair):
                self.assertEqual(compare_observations(Mock(return_value=json.dumps(pair)), "Compare readings.",
                                                      saved, current), pair if valid else None)

    def test_pure_change_can_be_verified_without_giving_the_reader_the_reference_values(self):
        comparison = {"previous_value": "A5", "current_value": "Q4"}
        context = {"goal": "Report changes to the gallery's room.", "observed_values": comparison}
        pages = {"web": [{"url": "https://gallery.example/rooms", "text": "Today's room is Q4."}]}
        report = "The gallery moved from A5 to Q4."
        good = comparison | {"extra_claim": None}
        for statement, extracted, accepted in [
            (report, good, True),
            ("The gallery moved from Q4 to A5.", good | {"previous_value": "Q4", "current_value": "A5"}, False),
            (report + " The cost increased.", good | {"extra_claim": "The cost increased."}, False),
        ]:
            with self.subTest(statement=statement):
                model = Mock(side_effect=["NO", json.dumps(extracted)])
                self.assertEqual(verify_web_update(model, context, pages, statement), accepted)
                reader_input = json.loads(model.call_args.args[0][-1]["content"])
                self.assertEqual(reader_input, {"goal": context["goal"], "proposed_update": statement})
        for statement in (report + " Tickets cost $50.", "The gallery moved from A52 to Q4."):
            model = Mock(return_value="NO")
            self.assertFalse(verify_web_update(model, context, pages, statement))
            model.assert_called_once()

    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.store = Store(folder, 0, 2**20)
        self.anchor = datetime(2026, 3, 1, 9, tzinfo=UTC)
        self.identifier = str(uuid4())
        self.generate = Mock()
        self.goals = Goals(self.store, generate=self.generate)
        self.definition = {"prompt": "Watch the register for changes.", "frequency_minutes": 60,
                           "scheduled_at": self.anchor.isoformat(), "zone": "UTC"}
        saved = self.goals.save(self.identifier, self.definition, anchor=self.anchor)
        self.definition["revision"] = saved["revision"]

    def test_silent_baseline_and_invalid_later_memory_preserve_observations(self):
        plan = '{"tools":[{"name":"archive","query":"register"}]}'
        baseline = {"scratchpad": ["Previous register value was 53."]}
        self.generate.side_effect = [plan, "NO_UPDATE", json.dumps(baseline), plan, "Now 72.", "invalid JSON"]
        with patch("nex.goal_runner.evidence_for", side_effect=[{"value": 53}, {"value": 72}]):
            self.goals.run(self.anchor)
            first = self.goals.detail(self.identifier)
            self.assertEqual(first["plan_state"], baseline)
            self.assertEqual(first["artifact_count"], 0)
            self.goals.run(self.anchor)
            self.assertEqual(self.generate.call_count, 3)
            self.goals.run(self.anchor + timedelta(hours=1))
        next_writer = json.loads(self.generate.call_args_list[4].args[0][-1]["content"])
        self.assertEqual(next_writer["goal_state"], baseline)
        self.assertIn("72", next_writer["evidence"]["archive"])
        final = self.goals.detail(self.identifier)
        self.assertEqual((final["plan_state"], final["latest"], final["artifact_count"]), (baseline, "Now 72.", 1))

    def test_unverified_web_revision_cannot_publish_or_advance_progress(self):
        plan = '{"tools":[{"name":"web","query":"register"}]}'
        pages = [{"url": "https://example.test/register", "title": "Register", "text": "Value 53"}]
        self.generate.side_effect = [plan, "Value 90", "NO", "Still 90", "NO"]
        with patch("nex.goal_runner.evidence_for", return_value=pages):
            self.goals.run(self.anchor)
        revision = json.loads(self.generate.call_args_list[3].args[0][-1]["content"])
        self.assertEqual(revision["verification"]["draft"], "Value 90")
        self.assertIn("Value 53", revision["evidence"]["web"])
        current = self.goals.detail(self.identifier)
        self.assertTrue(current["error"])
        self.assertNotIn("plan_state", current)
        self.assertEqual(current["artifact_count"], 0)

    def test_edit_while_writing_state_discards_the_entire_stale_occurrence(self):
        def finish_late(messages, _limit):
            if messages[0]["content"] == GOAL_STATE_PROMPT:
                self.goals.save(self.identifier, self.definition | {"prompt": "Summarize the revised register."},
                                anchor=self.anchor)
                return '{"scratchpad":["Old baseline"]}'
            if "evidence" in json.loads(messages[-1]["content"]):
                return "Original baseline."
            return '{"sources":["none"]}'

        self.generate.side_effect = finish_late
        self.goals.run(self.anchor)
        current = self.goals.detail(self.identifier)
        self.assertEqual(current["prompt"], "Summarize the revised register.")
        self.assertNotIn("plan_state", current)
        self.assertIsNone(current["latest"])
        self.assertEqual(current["artifact_count"], 0)
