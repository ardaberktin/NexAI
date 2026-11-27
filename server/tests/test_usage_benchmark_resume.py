"""A restarted model trial must not reuse state from only part of a conversation."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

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
