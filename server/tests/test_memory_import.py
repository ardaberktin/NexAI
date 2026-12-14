"""Review, save and recall imported data through the unlocked account API."""

import json
from unittest.mock import Mock
from uuid import uuid4

from conversation_fixtures import model
from nex.active_memory import ActiveMemory
from test_hosted_accounts import HostedAccountFixture

IMPORT = "workspace/studio/memory"
PROJECT = "Mosslight is a birdwatching log using SQLite, in beta as of 2026-10-16."
ORIGINAL = "# Memory\n\n## Personal notes\n- Lives in Lyon.\n- Plays cello.\n"
UPDATE = "Moved to Porto in June 2026."
SAMPLE = """```text
## Identity
[2026-06-11] The user moved to Porto in June.
## Projects
[2026-10-16] Mosslight is a birdwatching log, now in beta. Storage is SQLite.
## Interests
[unknown] The user plays the cello and grows tomatoes.
Imported from: ExampleAI
```"""


class MemoryImportTests(HostedAccountFixture):
    def setUp(self):
        super().setUp()
        self.phone = self.register_device("iphone")
        self.workspace = self.unlock(self.phone)
        self.app = self.host.owner
        self.generate = self.app.engines.generate_background = Mock()
        self.file = self.call("GET", "context")["memory"]

    def call(self, method, path, body=None, status=200):
        return self.request(method, path, self.phone["token"], body=body, workspace=self.workspace, status=status)

    def save(self, markdown):
        self.file = self.call("PUT", "context", self.file | {"markdown": markdown})

    def preview(self, status=200):
        return self.call("POST", IMPORT, {"text": SAMPLE, "revision": self.file["revision"]}, status)

    def test_confirmed_changes_reach_another_device_in_private_chat(self):
        self.save(ORIGINAL)
        self.generate.side_effect = [
            json.dumps({"facts": [UPDATE, "Plays the cello.", PROJECT, "Grows tomatoes."]}),
            json.dumps({"matches": [{"existing": 1, "proposed": 1, "action": "replace"},
                                    {"existing": 2, "proposed": 2, "action": "duplicate"}]}),
        ]
        preview = self.preview()
        self.assertEqual(preview, {"facts": [PROJECT, "Grows tomatoes."],
                                   "updates": [{"previous": "Lives in Lyon.", "text": UPDATE}]})
        extraction, comparison = (call.args[0] for call in self.generate.call_args_list)
        self.assertIn("Mosslight", json.loads(extraction[1]["content"])["export"])
        self.assertEqual(json.loads(comparison[1]["content"])["existing"], {"1": "Lives in Lyon.", "2": "Plays cello."})
        self.assertIsNone(comparison.tools)
        self.assertEqual(self.call("GET", "context")["memory"], self.file)
        change = preview["updates"][0]
        self.save(ORIGINAL.replace(change["previous"], change["text"]) + "\n## Imported memories\n- " + preview["facts"][0] + "\n")
        self.assertCountEqual([item["content"] for item in ActiveMemory(self.app.store).recall("")],
                              [PROJECT, UPDATE, "Plays cello."])

        mac = self.register_device("mac", self.user)
        session = self.unlock(mac, self.user)
        seen = []
        self.app.assistant.generate_conversation = model([], compose=lambda data: seen.append(data) or PROJECT)
        for question in ("Which database did I pick for Mosslight?", "How is my birdwatching log stored?"):
            payload = {"id": str(uuid4()), "text": question, "language": "en", "access": "private"}
            self.request("POST", "chat", mac["token"], workspace=session, body=payload)
            self.assertEqual(seen[-1]["question"], question)
            self.assertIn(PROJECT, [item["content"] for item in seen[-1]["active_memory"]["facts"]])
            self.assertNotIn("tomatoes", str(seen[-1]))
            self.assertNotIn("Lyon", str(seen[-1]))
        self.assertEqual(self.call("GET", "workspace/chat")["items"], [])

    def test_automatic_memory_lookup_uses_imports_but_general_questions_stay_public(self):
        self.save(ORIGINAL + "\n## Imported memories\n- " + PROJECT + "\n")
        seen = []
        self.app.assistant.generate_conversation = model([], compose=lambda data: seen.append(data) or "General answer.")
        self.call("POST", "chat", {"id": str(uuid4()), "text": "What is a birdwatching log?", "language": "en"})
        self.assertNotIn("active_memory", seen[-1])
        self.assertNotIn("Mosslight", str(seen[-1]))
        self.app.assistant.generate_conversation = model(
            [{"name": "memory", "file": "memory", "query": "Mosslight"}],
            compose=lambda data: seen.append(data) or PROJECT,
        )
        result = self.call("POST", "chat", {"id": str(uuid4()), "text": "What is my project Mosslight?", "language": "en"})
        self.assertEqual(result["engine"], "private_request")
        self.assertIn(PROJECT, [row["content"] for row in seen[-1]["tools"]["memory"]["active_facts"]])
        self.assertNotIn("Mosslight", str(self.call("GET", "workspace/chat")))

    def test_reimport_matches_existing_bullets_without_changing_the_document(self):
        self.save(ORIGINAL + "\n## Imported memories\n- " + PROJECT + "\n")
        self.generate.return_value = json.dumps({"facts": [PROJECT, PROJECT.lower()]})
        self.assertEqual(self.preview(), {"facts": []})
        self.generate.assert_called_once()
        self.assertEqual(self.call("GET", "context")["memory"], self.file)

    def test_only_safe_unique_bullets_are_targets_and_keyed_updates_keep_the_label(self):
        self.save("# Memory\nFree text\n- API key is sensitive\n- Repeat\n- Repeat\n- **Location** — In Lyon.\n")
        self.generate.side_effect = [json.dumps({"facts": [UPDATE]}),
                                     '{"matches":[{"proposed":1,"existing":1,"action":"replace"}]}']
        result = self.preview()
        self.assertEqual(result["updates"][0]["text"], "**Location** — " + UPDATE)
        context = json.loads(self.generate.call_args.args[0][1]["content"])
        self.assertEqual(context["existing"], {"1": "**Location** — In Lyon."})

    def test_stale_or_invalid_comparisons_cannot_change_the_file(self):
        self.save(ORIGINAL)
        self.call("POST", IMPORT, {"text": SAMPLE, "revision": "stale"}, 409)
        self.generate.assert_not_called()
        for response in ("", '{"matches":[{"proposed":1,"existing":99,"action":"replace"}]}',
                         '{"matches":[{"proposed":true,"existing":1,"action":"duplicate"}]}'):
            self.generate.side_effect = [json.dumps({"facts": [UPDATE]}), response]
            self.preview(503)
        self.assertEqual(self.call("GET", "context")["memory"], self.file)

    def test_replacing_a_chat_note_removes_its_old_search_entries_only(self):
        memory = ActiveMemory(self.app.store)
        old = "Current location is Lyon, a city in France."
        memory.upsert(old, old, source_id=str(uuid4()), sync_markdown=False)
        memory.upsert("Unrelated", "Kept outside the file.", sync_markdown=False)
        self.save("# Memory\n## Saved on request\n- " + old + "\n")
        self.save(self.file["markdown"].replace(old, UPDATE))
        self.assertCountEqual([item["content"] for item in memory.recall("")], ["Kept outside the file.", UPDATE])
