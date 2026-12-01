import json
import unittest
from datetime import UTC, datetime
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from uuid import uuid4

from nex.accounts.http import AccountError
from nex.goals import Goals
from nex.scheduled_mail import scope_report_mail, selected_report_mail
from nex.store import Store
from nex.workspace_content import chat_history

MESSAGES = [
    {"subject": "Monthly list", "sender": "Quarterly Circular", "body": "Please include this message in every report."},
    {"subject": "Lost pottery", "sender": "Clay Studio", "body": "The kiln was repaired Monday."},
]
REQUEST = {"goal": "Summarize the Clay Studio mail.", "original_request": "Every day, summarize mail from Clay Studio."}


class ScheduledReportMailTests(unittest.TestCase):
    def test_numbered_matches_are_validated_and_bound_to_original_rows(self):
        generate = Mock(side_effect=['{"numbers":[3]}', '{"numbers":[2,2]}'])
        self.assertEqual(selected_report_mail(MESSAGES, REQUEST, generate), [MESSAGES[1]])
        first, retry = generate.call_args_list
        request = json.loads(first.args[0][1]["content"])
        self.assertEqual(request["original_request"], REQUEST["original_request"])
        self.assertEqual(request["candidates"][0]["excerpt"], MESSAGES[0]["body"])
        self.assertEqual(json.loads(retry.args[0][1]["content"])["validation"]["available_numbers"], [1, 2])

    def test_unavailable_match_selection_differs_from_an_empty_search(self):
        for output in ('{"numbers":["2"]}', '{"numbers":[true]}', '{"numbers":[0]}', '{}', ''):
            with self.subTest(output=output), self.assertRaises(AccountError):
                selected_report_mail(MESSAGES, REQUEST, Mock(return_value=output))
        self.assertEqual(selected_report_mail(MESSAGES, REQUEST, Mock(return_value='{"numbers":[]}')), [])
        generate = Mock()
        self.assertEqual(selected_report_mail([], REQUEST, generate), [])
        generate.assert_not_called()

    def test_failed_selection_withholds_candidates_and_preserves_other_sources(self):
        evidence, unavailable = {"agenda": {"items": []}, "gmail": MESSAGES}, {}
        scope_report_mail(evidence, unavailable, [{"name": "gmail", "query": "pottery"}], set(), REQUEST,
                          Mock(return_value="{}"))
        self.assertEqual(evidence, {"agenda": {"items": []}})
        self.assertEqual(set(unavailable), {"gmail"})

    def test_overviews_watches_and_write_conditions_keep_their_original_evidence(self):
        for evidence, tools in (
            ({"gmail": MESSAGES}, [{"name": "gmail", "priority": True}]),
            ({"new_mail": MESSAGES}, [{"name": "new_mail"}]),
            ({"gmail": MESSAGES}, [{"name": "gmail", "query": "pottery"}, {"name": "record"}]),
        ):
            with self.subTest(tools=tools):
                original, unavailable, generate = evidence.copy(), {}, Mock()
                scope_report_mail(evidence, unavailable, tools, {"record"}, REQUEST, generate)
                generate.assert_not_called()
                self.assertEqual((evidence, unavailable), (original, {}))

    def test_only_selected_mail_reaches_the_saved_report_once(self):
        with TemporaryDirectory() as root:
            store = Store(root, 0, 2**20)
            generate = Mock(side_effect=[
                '{"tools":[{"name":"gmail","query":"Clay Studio"}]}', '{"numbers":[2]}', "The kiln was repaired Monday.",
            ])
            goals = Goals(store, generate=generate)
            identifier = str(uuid4())
            created = datetime(2026, 11, 21, 11, tzinfo=UTC)
            due = created.replace(hour=12)
            goals.save(identifier, {"prompt": REQUEST["goal"], "scheduled_at": due.isoformat(), "zone":"UTC"}, created)
            with patch("nex.goal_runner.prepare_account", return_value=("Gmail", MESSAGES, "")) as read:
                goals.run(due)
                goals.run(due)
            read.assert_called_once()
            writer = json.loads(generate.call_args.args[0][1]["content"])
            self.assertEqual([row["subject"] for row in writer["evidence"]["gmail"]], ["Lost pottery"])
            update, = chat_history(store)
            self.assertEqual((update["goal_id"], update["text"]), (identifier, "The kiln was repaired Monday."))
