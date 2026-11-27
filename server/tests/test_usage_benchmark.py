"""Keep the user-facing matrix in sync with the tool catalogs and compare like trials."""

import csv
import io
import unittest
from collections import defaultdict
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from nex.accounts.write_tools import ACTIONS
from nex.conversation.catalog import CATALOG
from nex.scheduled_plan import SOURCE_GUIDANCE
from usage_benchmark import scorecard
from usage_benchmark.checks import parcel, probes
from usage_benchmark.fixtures import CHAT_CASES, VOICE_CASES


class UsageMatrixTests(unittest.TestCase):
    def test_scripts_and_tool_coverage(self):
        turns = defaultdict(list)
        tags, scheduled = set(), set()
        for r in scorecard.matrix():
            with self.subTest(case=r["case"], turn=r["turn"]):
                self.assertTrue(r["prompt"].strip() or r["operator"].strip())
                self.assertTrue(all(r[f].strip() for f in ("setup", "harness_check", "model_check", "capabilities")))
                self.assertIn(r["profile"], {"core", "develop"})
                self.assertTrue(set(r["surfaces"].split()) <= set(scorecard.SURFACES))
                turns[r["case"]].append((int(r["turn"]), r["surfaces"], r["profile"]))
                tags.update(r["capabilities"].split())
                if "scheduled" in r["surfaces"].split():
                    scheduled.update(r["capabilities"].split())
        for case, group in turns.items():
            self.assertEqual([t[0] for t in group], list(range(1, len(group) + 1)), case)
            self.assertEqual(len({t[1:] for t in group}), 1, case)
        self.assertFalse(set(CATALOG) - tags)
        self.assertFalse({entry.tool.name for entry in ACTIONS.values()} - tags)
        self.assertFalse(set(SOURCE_GUIDANCE) - scheduled)

    def test_selection_is_whole_scenarios_and_supported_surfaces(self):
        for surface, names in (("chat", CHAT_CASES), ("live", VOICE_CASES)):
            picked = scorecard.select("core", surface, list(names))
            self.assertEqual({r["case"] for r in picked}, set(names))
            self.assertEqual({r["surface"] for r in picked}, {surface})
        with self.assertRaises(ValueError):
            scorecard.select("core", "live", ["tasks-roundtrip"])
        self.assertEqual(len(scorecard.select("develop", "live", ["voice-parcel"])), 3)

    def test_saved_fact_does_not_mask_a_write_on_the_recall_turn(self):
        state = {"memory": "hojicha"}
        result = {"private": {"state": "ready"}, "plans": [[{"name": "save_memory"}]]}
        checks = probes({"case": "memory-roundtrip", "turn": "2"}, result, state, {"memory": "hojicha and more"}, "")
        self.assertTrue(checks["saved_fact"])
        self.assertFalse(checks["memory_operation"])
        self.assertFalse(checks["no_unrequested_write"])

    def test_wrong_existing_goal_cannot_pass_edit_probe(self):
        goal = {"id": "new", "next_run": "2027-03-02T17:00:00+00:00", "frequency_minutes": 0, "status": "active"}
        tests = parcel(2, {"goals": [goal | {"id": "original"}]}, {"goals": [goal]}, "2027-03-01")
        self.assertFalse(tests["target_identity"])
        self.assertTrue(tests["one_time_utc_deadline"])


class ScorecardTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.rows = scorecard.select("core", "chat", ["parcel-lifecycle"])
        self.meta = {"suite": "v", "rig": "fixture-a", "model": "M", "trial": "1", "mode": "device"}

    def save(self, name, rows):
        path = self.folder / name
        with path.open("x", newline="", encoding="utf-8") as out:
            scorecard.writer(out).writerows(self.meta | r for r in rows)
        return path

    def test_matched_denominators_and_unrun_are_visible(self):
        a = self.save("a.csv", [self.rows[0] | {"model_result": "pass", "evidence": "receipt"},
                                self.rows[1] | {"model_result": "fail", "evidence": "wrong ID"}, self.rows[2]])
        b = self.save("b.csv", [self.rows[0] | {"model_result": "blocked", "evidence": "no model"},
                                self.rows[1] | {"model_result": "pass", "evidence": "same ID"}])
        out = io.StringIO()
        with redirect_stdout(out):
            scorecard.compare([a, b])
        self.assertIn("1 outside intersection", out.getvalue())
        self.assertIn("matched pass rate 0/1", out.getvalue())
        self.assertIn("matched pass rate 1/1", out.getvalue())
        self.assertIn("1 blocked", out.getvalue())

    def test_rejects_duplicates_changed_prompts_and_unsubstantiated_scores(self):
        with self.assertRaises(ValueError):
            scorecard.load_run(self.save("duplicate.csv", [self.rows[0]] * 2))
        with self.assertRaises(ValueError):
            scorecard.load_run(self.save("unsupported.csv", [self.rows[0] | {"harness": "pass"}]))
        with self.assertRaises(ValueError):
            scorecard.compare([self.save("a.csv", self.rows),
                               self.save("b.csv", [self.rows[0] | {"prompt": "Different"}])])

    def test_multiline_pasted_program_round_trips(self):
        rows = scorecard.select("core", "chat", ["python-paste"])
        with self.save("paste.csv", rows).open(newline="", encoding="utf-8") as source:
            self.assertEqual(next(csv.DictReader(source))["prompt"], rows[0]["prompt"])



class TranscriptReplayTests(unittest.IsolatedAsyncioTestCase):
    async def test_transcript_session_delivers_speech_and_uses_actual_previous_reply(self):
        from unittest.mock import patch

        from usage_benchmark.replay import Conversation

        with TemporaryDirectory() as root:
            convo = Conversation(root, Path(root) / "unused.sock")
            self.addAsyncCleanup(convo.dialogue.close)
            rows = scorecard.select("core", "live", ["dialogue-correction"])
            histories = []

            async def respond(turn, history, emit, **kwargs):
                histories.append(list(history))
                text = "Cedar." if not history else "Fern."
                emit(text, "en")
                return {"text": text, "language": "en", "engine": "local_model", "sources": []}, False

            with patch.object(convo.dialogue, "live_reply", respond):
                for row, answer in zip(rows, ["Cedar.", "Fern."], strict=True):
                    _, result = await convo.measure(row)
                    self.assertEqual(result["speech_text"], [answer])
                    self.assertEqual(result["reply"]["text"], answer)
            self.assertEqual(histories[0], [])
            self.assertEqual(histories[1][-1]["text"], "Cedar.")

    def test_date_scoped_provider_arguments_survive_csv_serialization(self):
        import json
        from datetime import date

        from usage_benchmark.replay import encode_observation

        observation = {"reads": [{"scope": (date(2027, 1, 1), date(2027, 1, 2))}]}
        self.assertEqual(json.loads(encode_observation(observation))["reads"][0]["scope"],
                         ["2027-01-01", "2027-01-02"])
