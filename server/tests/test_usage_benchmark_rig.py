"""Validate restart behavior and provider boundaries used by the live-model comparison."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from nex.accounts.intent import AccountIntent
from usage_benchmark.rig.providers import exact_mail
from usage_benchmark.rig.run import completed_groups
from usage_benchmark.scorecard import key


class ResumeTests(unittest.TestCase):
    def test_interrupted_turn_replays_whole_conversation(self):
        finished = {"case": "a", "surface": "chat", "turn": "1"}
        first = {"case": "b", "surface": "live", "turn": "1"}
        second = first | {"turn": "2"}
        with TemporaryDirectory() as folder:
            output = Path(folder) / "evidence.jsonl"
            output.write_bytes((json.dumps(finished) + "\n" + json.dumps(first) + '\n{"case":"b"').encode())
            self.assertEqual(completed_groups(output, [finished, first, second]), {key(finished)})
            self.assertEqual([json.loads(line) for line in output.read_text().splitlines()], [finished])

    def test_duplicate_evidence_is_rejected_before_rewriting(self):
        row = {"case": "a", "surface": "chat", "turn": "1"}
        with TemporaryDirectory() as folder:
            output = Path(folder) / "evidence.jsonl"
            original = (json.dumps(row) + "\n") * 2
            output.write_text(original)
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                completed_groups(output, [row])
            self.assertEqual(output.read_text(), original)


class ProviderFilterTests(unittest.TestCase):
    def test_exact_phrase_and_individual_words_have_different_results(self):
        for variants, expected in [((), ["Sample A"]), (("violet compass",), ["Sample A", "Sample D"])]:
            intent = AccountIntent("gmail", False, topic="violet compass", unread=True, search_variants=variants)
            ledger = []
            with self.subTest(variants=variants):
                self.assertEqual([r["subject"] for r in exact_mail(intent, ledger)], expected)
                self.assertIn("is:unread", ledger[0]["gmail_filter"])
