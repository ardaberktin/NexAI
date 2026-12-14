"""Exercise private image and memory workflows through the real account API."""

import base64
import io
import json
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from PIL import Image

from conversation_fixtures import model
from nex.active_memory import ActiveMemory
from nex.conversation.plan_validation import validated
from nex.studio.activity import activity
from test_hosted_accounts import PASSWORD, HostedAccountFixture

ROOT = "workspace/studio/"


def png():
    stream = io.BytesIO()
    Image.new("RGB", (32, 48), "#00ac88").save(stream, "PNG")
    return stream.getvalue()


class StudioTests(HostedAccountFixture):
    def setUp(self):
        super().setUp()
        self.phone = self.register_device("iphone")
        self.workspace = self.unlock(self.phone)
        self.store = self.host.owner.store

    def call(self, method, route, body=None, status=200):
        return self.request(method, route, self.phone["token"], body=body, workspace=self.workspace, status=status)

    def test_private_image_retry_avatar_and_deletion(self):
        assistant = self.host.owner.assistant
        outcomes = []

        def compose(data):
            outcomes.append(data)
            return "Synthetic result."

        assistant.generate_conversation = model([{"name": "create_image", "query": "Blue lighthouse"}], compose=compose)
        assets = Path(self.store.root) / "dummy"
        (assets / "sd").mkdir(parents=True)
        (assets / "sd/sd-cli").touch()
        (assets / "dreamshaper.gguf").touch()
        blob = png()

        def rendering(*_):
            item = self.call("GET", "privacy/inbox")["items"][0]
            self.assertEqual(item["state"], "working")
            self.assertTrue(item["image_request"])
            self.assertNotIn("has_image", item)
            self.assertNotIn("tools", item)
            return blob

        with (patch("nex.studio.images.studio_assets", return_value=assets),
              patch("nex.studio.images.render", side_effect=rendering) as render):
            for text, private in (("Draw a blue lighthouse.", False), ("Can you paint a lighthouse in blue?", True)):
                self.call("PUT", "workspace/chat-privacy", {"setting": "enabled", "enabled": private})
                identifier = str(uuid4())
                payload = {"id": identifier, "language": "en", "text": text}
                if private:
                    payload["access"] = "private"
                for _ in range(2):
                    result = self.call("POST", "chat", payload)
                    self.assertEqual(result["engine"], "private_request")
                    item = self.call("GET", "privacy/inbox")["items"][0]
                    self.assertIs(item["private_message"], private)
                    self.assertTrue(item["image_request"] and item["has_image"])
                self.assertEqual(outcomes[-1]["question"], text)
                self.assertTrue(outcomes[-1]["tools"]["create_image"]["attached"])
            self.assertEqual(render.call_count, 2)
        self.assertEqual(self.call("GET", "workspace/chat")["items"], [])
        self.assertTrue(self.call("GET", "privacy/inbox")["items"][0]["has_image"])
        path = ROOT + "image?id=" + identifier
        self.request("GET", path, self.phone["token"], status=403)
        data = self.call("GET", path)
        self.assertEqual(base64.b64decode(data["image"]), blob)
        avatar = self.call("PUT", ROOT + "picture", data)
        with Image.open(io.BytesIO(base64.b64decode(avatar["image"]))) as picture:
            self.assertEqual(picture.size, (384, 384))
        self.accounts.create("guest", PASSWORD)
        guest = self.login("guest")
        session = self.unlock(guest)
        self.request("GET", path, guest["token"], workspace=session, status=404)
        self.assertIsNone(self.request("GET", ROOT + "picture", guest["token"], workspace=session)["image"])
        self.call("POST", "privacy/dismiss", {"id": identifier})
        self.call("GET", path, status=404)
        self.assertEqual(self.call("GET", ROOT + "picture"), avatar)
        self.call("PUT", ROOT + "picture", {"image": "garbage"}, 400)
        self.assertIsNone(self.call("PUT", ROOT + "picture", {"reset": True})["image"])

    def test_generation_failure_is_model_evidence(self):
        seen = []
        assistant = self.host.owner.assistant
        assistant.generate_conversation = model([{"name": "create_image", "query": "Water lilies"}],
                                                compose=lambda data: seen.append(data) or "Synthetic failure.")
        with patch("nex.studio.images.studio_assets", return_value=Path(self.store.root) / "absent"):
            self.call("POST", "chat", {"id": str(uuid4()), "language": "en", "text": "Sketch water lilies."})
        self.assertEqual(seen[0]["tools"]["create_image"]["status"], "unavailable")
        item = self.call("GET", "privacy/inbox")["items"][0]
        self.assertTrue(item["image_request"])
        self.assertFalse(item["private_message"])
        self.assertNotIn("has_image", item)
        with self.assertRaises(ValueError):
            validated([{"name": "create_image", "query": ""}])
        with self.assertRaises(ValueError):
            validated([{"name": "create_image", "query": "Lake"}, {"name": "web", "query": "Lake"}])

    def test_memory_preview_is_untrusted_and_only_confirmed_items_are_indexed(self):
        facts = ["I grow heirloom tomatoes.", "I grow heirloom tomatoes.", "API key is synthetic.", "I like tea."]
        generate = Mock(return_value=json.dumps({"facts": facts}))
        self.host.owner.engines.generate_background = generate
        payload = {"text": "I grow heirloom tomatoes. I like tea.\nPassword is synthetic."}
        self.request("POST", ROOT + "memory", self.phone["token"], body=payload, status=403)
        before = self.call("GET", "context")["memory"]
        result = self.call("POST", ROOT + "memory", payload)
        self.assertEqual(result, {"facts": [facts[0], facts[3]]})
        self.assertNotIn("synthetic", generate.call_args.args[0][1]["content"])
        self.assertEqual(self.call("GET", "context")["memory"], before)
        active = ActiveMemory(self.store)
        self.assertEqual(active.count(), 0)
        saved = self.call("PUT", "context", before | {"markdown": before["markdown"] + "\n## Imported memories\n- " + facts[0]})
        self.assertEqual(active.recall("heirloom")[0]["content"], facts[0])
        self.assertEqual(active.count(), 1)
        self.call("PUT", "context", before, 409)
        self.call("PUT", "context", saved | {"markdown": before["markdown"]})
        self.assertEqual(active.count(), 0)
        generate.return_value = ""
        self.call("POST", ROOT + "memory", payload, 503)
        self.call("POST", ROOT + "memory", {"text": " "}, 400)

    def test_browser_control_is_exclusive_expires_and_rejects_stale_input(self):
        route = ROOT + "activity"
        self.request("GET", route, self.phone["token"], status=403)
        mac = self.register_device("mac", self.user)
        token = self.unlock(mac, self.user)
        with activity(self.store, "browser") as browser:
            browser.update(frame="AAAA")
            identifier = self.call("GET", route)["id"]
            command = {"action": "tap", "id": identifier, "x": 0.15, "y": 0.7}
            self.call("POST", route, command | {"x": -1}, 400)
            self.call("POST", route, command)
            self.assertTrue(self.call("GET", route)["mine"])
            self.request("POST", route, mac["token"], workspace=token, body=command, status=400)
            self.assertEqual(browser.next_input(finish=True), ("tap", 0.15, 0.7))
            self.assertIsNone(browser.next_input(finish=True))
            browser.until = 0
            self.assertEqual(browser.next_input(finish=True), ("finish",))
        self.call("POST", route, command, 400)
        self.assertEqual(self.call("GET", route), {"cursor": "idle"})
