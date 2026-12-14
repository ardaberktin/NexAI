import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

from nex.active_memory import ActiveMemory
from nex.feed import Feed, stamp
from nex.goals import Goals
from nex.store import Store
from nex.workspace_features import update
from nex.workspace_ideas import WorkspaceIdeas, context, ideas

CARD = {"title": "Compare lenses", "detail": "Choose fields for the catalog.",
        "prompt": "Make a comparison table for my amber lens catalog.", "destination": "chat"}
RESPONSE = json.dumps({"ideas": [CARD]})


class WorkspaceIdeasTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = Store(root, 0, 2**26)
        self.workspace = WorkspaceIdeas(self.store)

    def refresh(self, generate):
        self.workspace.enqueue()
        self.workspace.run(generate)
        result = self.workspace.overview()
        self.assertFalse(result["pending"])
        return result

    def test_schema_and_legacy_fences_produce_the_same_complete_draft(self):
        array = json.dumps([CARD])
        for response in (RESPONSE, array, array + "\n```", "```json\n" + RESPONSE + "\n```"):
            with self.subTest(response=response):
                model = Mock(return_value=response)
                item, = ideas(self.store, model)
                model.assert_called_once()
                messages, _ = model.call_args.args
                self.assertIs(messages.thinking, False)
                schema = messages.response_format["json_schema"]["schema"]
                cards = schema["properties"]["ideas"]
                self.assertEqual(set(cards["items"]["required"]), set(CARD))
                self.assertEqual(item["prompt"], CARD["prompt"])

    def test_one_repair_keeps_context_and_never_passes_bad_output_as_evidence(self):
        memory = ActiveMemory(self.store)
        for project in ("Organize my amber lens catalog.", "I am inventorying amber lenses."):
            memory.upsert("Project", project)
            for rejected in (None, TimeoutError(), '[{"title":"discarded draft"}', '[{}]', RESPONSE + " trailing"):
                with self.subTest(project=project, rejected=rejected):
                    model = Mock(side_effect=[rejected, RESPONSE])
                    with self.assertLogs("nex.idea_generation") as log:
                        result = self.refresh(model)
                    self.assertFalse(result["failed"])
                    self.assertEqual(model.call_count, 2)
                    first, second = [json.loads(call.args[0][1]["content"]) for call in model.call_args_list]
                    self.assertIn(project, str(first["active_memory"]))
                    self.assertEqual(second["active_memory"], first["active_memory"])
                    self.assertIn("validation_error", second)
                    self.assertNotIn("discarded draft", str(second))
                    self.assertNotIn(project, str(log.output))

    def test_exhausted_repair_preserves_cards_and_explicit_empty_clears_them(self):
        saved = self.refresh(Mock(return_value=RESPONSE))
        for bad in ({"title": "Missing fields"}, CARD | {"prompt": "x" * 501}, CARD | {"prompt": "api key"},
                    CARD | {"detail": "\ud800"}, CARD | {"title": "bad\x00title"}):
            model = Mock(return_value=json.dumps([bad]))
            with self.assertLogs("nex.idea_generation"):
                self.assertEqual(self.refresh(model), saved | {"failed": True})
            self.assertEqual(model.call_count, 2)
        model = Mock(return_value='{"ideas":[]}')
        self.assertEqual(self.refresh(model), {"items": [], "failed": False, "pending": False})
        model.assert_called_once()

    def test_duplicate_titles_and_prompts_keep_first_valid_card_and_refresh_avoids_previous_titles(self):
        goal = {"title": "Review the catalog", "detail": "Track additions.",
                "prompt": "Review weekly.", "destination": "goal"}
        response = [CARD, CARD | {"title": "Other", "prompt": CARD["prompt"].upper()},
                    CARD | {"title": "Compare   lenses", "prompt": "Another"}, None, goal]
        result = self.refresh(Mock(return_value=json.dumps(response)))
        self.assertEqual([item["opens_goal"] for item in result["items"]], [False, True])
        self.assertEqual(Goals(self.store).overview(), [])
        new = CARD | {"title": "Outline the catalog", "prompt": "Draft an outline."}
        model = Mock(return_value=json.dumps([CARD, new]))
        second = self.refresh(model)
        model.assert_called_once()
        data = json.loads(model.call_args.args[0][1]["content"])
        self.assertEqual(data["previous_titles"], [CARD["title"], goal["title"]])
        self.assertNotIn(CARD["prompt"], str(data))
        self.assertEqual([item["prompt"] for item in second["items"]], [new["prompt"]])

    def test_same_title_or_draft_requests_one_alternative_without_an_unbounded_loop(self):
        self.refresh(Mock(return_value=RESPONSE))
        for repeat in (CARD | {"title": "A different title"}, CARD | {"prompt": "A different prompt"}):
            other = CARD | {"title": "Draft an outline", "prompt": "Outline the catalog."}
            model = Mock(side_effect=[json.dumps([repeat]), json.dumps([other])])
            result = self.refresh(model)
            self.assertEqual(model.call_count, 2)
            self.assertNotEqual(model.call_args_list[0].args[0][0], model.call_args_list[1].args[0][0])
            self.assertEqual(result["items"][0]["title"], other["title"])
            self.refresh(Mock(return_value=RESPONSE))
        same = Mock(return_value=RESPONSE)
        retained = self.refresh(same)
        self.assertEqual(same.call_count, 2)
        self.assertEqual(retained["items"][0]["title"], CARD["title"])
        self.assertFalse(retained["failed"])

    def test_feature_change_stops_repair_and_preserves_successor_job(self):
        def change(*_):
            update(self.store, "goals", False)
            self.workspace.enqueue()
            return "broken"

        model = Mock(side_effect=change)
        self.workspace.enqueue()
        with self.assertLogs("nex.idea_generation"):
            self.workspace.run(model)
        self.assertEqual(self.workspace.overview(), {"items": [], "failed": False, "pending": True})
        model.assert_called_once()
        replacement = Mock(return_value=json.dumps([CARD | {"destination": "goal"}, CARD]))
        self.workspace.run(replacement)
        schema = replacement.call_args.args[0].response_format["json_schema"]["schema"]
        card = schema["properties"]["ideas"]["items"]
        self.assertEqual(card["properties"]["destination"]["enum"], ["chat"])
        item, = self.workspace.overview()["items"]
        self.assertFalse(item["opens_goal"])

    def test_context_distinguishes_feed_defaults_and_excludes_stale_or_disabled_data(self):
        feed = Feed(self.store)
        settings = feed.overview("UTC")["settings"]
        self.assertEqual(context(self.store)["feed_interests"], "")
        feed.update(settings | {"prompt": "Canadian optics research"})
        saved = {"title": "New lenses", "summary": "Compare materials.", "url": "https://example.org/private"}
        now = datetime.now(UTC)
        with self.store.connect() as db:
            db.execute("INSERT INTO feed_saved VALUES(?,?,?)", ("id", json.dumps(saved), stamp(now)))
            db.execute("INSERT INTO feed_editions VALUES(?,?,?)",
                       ("day", stamp(now - timedelta(days=3)), json.dumps([{"title": "Observatory"}])))
        self.assertEqual(context(self.store)["recent_headlines"], [])
        with self.store.connect() as db:
            db.execute("UPDATE feed_editions SET generated=?", (stamp(now),))
        data = context(self.store)
        self.assertEqual(data["feed_interests"], "Canadian optics research")
        self.assertEqual(data["recent_headlines"], ["Observatory"])
        self.assertEqual(data["saved_stories"], [{"title": "New lenses", "summary": "Compare materials."}])
        update(self.store, "feed", False)
        hidden = context(self.store)
        self.assertFalse(hidden["saved_stories"] or hidden["recent_headlines"] or hidden["feed_interests"])

    def test_recent_project_reaches_model_alongside_unrelated_active_goal(self):
        Goals(self.store).save(str(uuid4()), {"prompt": "Water the plants", "zone": "UTC", "frequency_minutes": 0})
        ActiveMemory(self.store).upsert("Catalog", "Amber lens project", category="project")
        model = Mock(return_value=RESPONSE)
        self.refresh(model)
        data = json.loads(model.call_args.args[0][1]["content"])
        self.assertEqual(data["active_goals"], ["Water the plants"])
        self.assertIn("Amber lens project", str(data["active_memory"]))
