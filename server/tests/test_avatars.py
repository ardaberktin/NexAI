"""Avatar creation and account sync through the protected native workspace API."""

import base64
import io
import json
import subprocess
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from nex.studio import images
from test_hosted_accounts import PASSWORD, HostedAccountFixture

PICTURE = "workspace/studio/picture"


def fixture():
    stream = io.BytesIO()
    Image.linear_gradient("L").convert("RGB").save(stream, format="PNG")
    return stream.getvalue()


class AvatarTests(HostedAccountFixture):
    def setUp(self):
        super().setUp()
        self.phone = self.register_device("iphone")
        self.session = self.unlock(self.phone)
        self.store = self.host.owner.store
        assets = Path(self.store.root) / "assets-test"
        (assets / "sd").mkdir(parents=True)
        (assets / "sd/sd-cli").touch()
        (assets / "dreamshaper.gguf").touch()
        self.enterContext(patch.object(images, "studio_assets", return_value=assets))

    def change(self, status=200, **body):
        return self.request("PUT", PICTURE, self.phone["token"], body=body, workspace=self.session, status=status)

    def read(self, path=PICTURE):
        return self.request("GET", path, self.phone["token"], workspace=self.session)

    def test_character_design_preview_approval_and_restore(self):
        traits = {"form": "rabbit", "coat": "#6622aa", "accent": "#ff8800", "badge": "moon",
                  "detail": "glasses", "outfit": "cape"}
        generate = Mock(return_value=json.dumps(traits))
        self.host.owner.engines.generate_background = generate
        before = self.change(image=base64.b64encode(fixture()).decode())
        for prompt in ("Purple rabbit with glasses", "A bespectacled bunny, violet fur"):
            draft = self.change(character_prompt=prompt)["character"]
            messages = generate.call_args.args[0]
            self.assertEqual(json.loads(messages[1]["content"]), {"description": prompt})
            self.assertFalse(messages.thinking)
            self.assertEqual(draft, traits | {"finish": "soft"})
            self.assertEqual(self.read(), before)
        first = self.change(character=draft | {"finish": "glow"}, revision=1)
        self.assertEqual(first["style"], "animation")
        self.assertEqual(first["image"], before["image"])
        self.assertEqual(first["character"]["finish"], "glow")
        second = self.change(character=draft | {"form": "owl"})
        self.assertEqual(second["history"][0]["character"], first["character"])
        self.assertEqual(self.read("privacy/inbox?avatar_revision=1")["avatar"], second)
        restored = self.change(restore=second["history"][0]["id"])
        self.assertEqual(restored["character"], first["character"])
        self.assertEqual(restored["history"][0]["character"], second["character"])
        self.assertEqual(self.change(style="image")["character"], first["character"])
        reset = self.change(character=None)
        self.assertIsNone(reset["character"])
        self.assertEqual(len(reset["history"]), 2)
        self.assertEqual(len(self.change(delete=reset["history"][0]["id"])["history"]), 1)

    def test_unavailable_model_or_invalid_design_is_never_applied(self):
        before = self.read()
        for raw in (None, "broken", '{"form":"robot"}'):
            self.host.owner.engines.generate_background = Mock(return_value=raw)
            self.change(503, character_prompt="A tiny robot")
        self.change(400, character={"form": "dog"})
        self.change(400, character_prompt=" ", prompt="two")
        self.assertEqual(self.read(), before)

    def test_preview_renders_once_and_only_approval_changes_the_avatar(self):
        prior = self.change(image=base64.b64encode(fixture()).decode())
        with patch.object(images, "render", return_value=fixture()) as render:
            for prompt in ("A tiny red robot with spectacles", "Paint an otter in a blue scarf"):
                previews = self.change(prompt=prompt)["previews"]
                self.assertIn(prompt, render.call_args.args[1])
                self.assertEqual([item["style"] for item in previews], ["original", "ink", "pixel", "dusk"])
                self.assertEqual(len({item["image"] for item in previews}), 4)
                self.assertEqual(self.read(), prior)
            self.assertEqual(render.call_count, 2)
        self.assertEqual(self.read("privacy/inbox")["items"], [])
        new = self.change(image=previews[2]["image"], revision=prior["revision"])
        self.assertNotEqual(new["image"], prior["image"])
        self.assertEqual(len(new["history"]), 1)
        restored = self.change(restore=new["history"][0]["id"], revision=new["revision"])
        self.assertEqual(restored["image"], prior["image"])
        self.assertEqual(len(restored["history"]), 1)
        self.assertNotIn(prompt, str(restored))

    def test_existing_picture_sync_restore_delete_and_conflict(self):
        mac = self.register_device("mac")
        session = self.unlock(mac)

        def poll(revision):
            return self.request("GET", f"privacy/inbox?threads=1&avatar_revision={revision}",
                                mac["token"], workspace=session)

        with self.store.privacy.transaction(write=True) as db:
            db.execute("INSERT INTO assistant_picture VALUES (1,?)",
                       (images.thumbnail(base64.b64encode(fixture()).decode()),))
        original = self.read()
        self.assertEqual(original["revision"], 0)
        self.assertIsNone(original["style"])
        self.assertNotIn("avatar", poll(0))
        animated = self.change(style="animation", revision=0)
        self.assertEqual(poll(0)["avatar"], animated)
        self.assertEqual(animated["image"], original["image"])
        self.change(409, reset=True, revision=0)
        reset = self.change(reset=True, revision=1)
        self.assertEqual(poll(1)["avatar"], reset)
        self.assertIsNone(reset["image"])
        identifier = reset["history"][0]["id"]
        restored = self.request("PUT", PICTURE, mac["token"], workspace=session,
                                body={"restore": identifier, "revision": 2})
        self.assertEqual(restored["image"], original["image"])
        self.assertEqual(restored["style"], "image")
        self.assertEqual(self.read(), restored)
        self.assertEqual(restored["history"], [])
        key = self.change(reset=True)["history"][0]["id"]
        self.change(409, delete=key, revision=2)
        result = self.change(delete=key, revision=4)
        self.assertEqual(result["history"], [])
        self.assertEqual(poll(4)["avatar"], result)
        self.change(404, restore=key)
        self.assertNotIn("avatar", poll(5))
        self.assertNotIn("avatar", self.read("privacy/inbox"))

    def test_history_pages_and_account_isolation(self):
        image = base64.b64encode(fixture()).decode()
        with patch("nex.studio.avatars.PAGE_SIZE", 1):
            for _ in range(2):
                self.change(image=image)
                page = self.change(reset=True)
            first = page["history"][0]["id"]
            self.assertTrue(page["more"])
            older = self.read(PICTURE + "?before=" + first)
            self.assertFalse(older["more"])
            self.assertNotEqual(first, older["history"][0]["id"])
        self.accounts.create("guest", PASSWORD)
        guest = self.login("guest")
        session = self.unlock(guest)
        self.assertEqual(self.request("GET", PICTURE, guest["token"], workspace=session)["history"], [])
        self.request("PUT", PICTURE, guest["token"], workspace=session, body={"restore": first}, status=404)
        self.request("PUT", PICTURE, guest["token"], workspace=session, body={"delete": first}, status=404)
        self.assertEqual(len(self.read()["history"]), 2)

    def test_invalid_failed_or_locked_previews_leave_no_drafts(self):
        before = self.read()
        with patch.object(images, "render") as render:
            self.request("PUT", PICTURE, self.phone["token"], body={"prompt": "test"}, status=403)
            for body in ({"prompt": " "}, {"prompt": "x" * 501}, {"prompt": "a", "reset": True},
                         {"style": "other"}, {"reset": 1}, {"reset": True, "revision": False}):
                self.change(400, **body)
            with images.renderer(self.store):
                self.change(429, prompt="Test")
            render.assert_not_called()
            render.side_effect = subprocess.TimeoutExpired("sd-cli", 155)
            self.change(503, prompt="Test")
            with patch.object(images, "studio_assets", return_value=self.store.root / "absent"):
                self.change(503, prompt="Test")
        self.assertEqual(before, self.read())
