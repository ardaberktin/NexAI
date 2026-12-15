"""Offline capture, local-only inference routing, prioritization and storage safeguards."""

import asyncio
import base64
import io
import json
import os
import tempfile
import threading
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from PIL import Image

from nex.live.dialogue import Dialogue
from nex.vision import migration, storage
from nex.vision.inference import Frame, Observer, messages, normalized
from nex.vision.linux import Motion, encode
from nex.vision.priority import vision_text
from nex.vision.resources import Resources


def frame(color, size=(640, 480)):
    data = io.BytesIO()
    Image.new("RGB", size, color).save(data, "JPEG", comment=b"private-metadata")
    return data.getvalue()


class VisionRuntime(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.dialogue = Dialogue(None, "/unused", "/paired")
        self.addAsyncCleanup(self.dialogue.close)
        self.dialogue.complete = AsyncMock(return_value="local output")
        for client in (self.dialogue.local, self.dialogue.mac):
            client.get = AsyncMock(return_value=Mock(is_success=True, json=lambda: {"modalities": {"vision": True}}))

    async def test_server_first_then_paired_mac_only_when_available(self):
        local, mac = self.dialogue.local, self.dialogue.mac
        self.assertEqual(await vision_text(self.dialogue, [], 100), "local output")
        self.assertIs(self.dialogue.complete.await_args.args[0], local)
        mac.get.assert_not_awaited()
        local.get.return_value.json = lambda: {"modalities": {"vision": False}}
        await vision_text(self.dialogue, [], 100)
        self.assertIs(self.dialogue.complete.await_args.args[0], mac)
        mac.get.return_value.json = dict
        self.assertEqual(await vision_text(self.dialogue, [], 100), "")
        self.assertEqual(self.dialogue.complete.await_count, 2)

    async def test_voice_and_chat_preempt_and_drop_the_pending_frame(self):
        for kind in ("voice", "chat"):
            started, cancelled = asyncio.Event(), asyncio.Event()

            async def delayed(*args, started=started, cancelled=cancelled, **kwargs):
                started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()

            self.dialogue.complete = delayed
            task = asyncio.create_task(vision_text(self.dialogue, [], 100))
            await asyncio.wait_for(started.wait(), 1)
            if kind == "voice":
                self.dialogue.enter()
            else:
                self.dialogue.priority.text_activity(1)
            self.assertEqual(await asyncio.wait_for(task, 1), "")
            self.assertTrue(cancelled.is_set())
            self.assertEqual(await vision_text(self.dialogue, [], 100), "")
            if kind == "voice":
                self.dialogue.leave()
            else:
                self.dialogue.priority.text_activity(-1)


class CaptureTests(unittest.TestCase):
    def test_model_input_budgets_pixels_and_recent_context_separately_from_capture(self):
        source = normalized(frame("green"))
        context = {"room": ["latest", "older"], "previous": [1, 2, 3]}
        image, text = messages(source, context)[-1]["content"]
        raw = base64.b64decode(image["image_url"]["url"].split(",")[1])
        with Image.open(io.BytesIO(raw)) as reduced:
            self.assertEqual(reduced.size, (320, 240))
        self.assertEqual(json.loads(text["text"]), {"room": ["latest"], "previous": [1, 2]})
        self.assertEqual(len(context["room"]), 2)

    def test_only_wait_for_an_active_sample_captured_before_the_question(self):
        observer = Observer(SimpleNamespace(store=None))
        now = datetime.now(UTC)
        analyzing, finish = threading.Event(), threading.Event()

        def analyze(_):
            analyzing.set()
            finish.wait(timeout=2)

        with patch.object(observer, "analyze", side_effect=analyze), \
                patch.object(observer.lock, "wait_for", wraps=observer.lock.wait_for) as wait:
            observer.submit(Frame("mac", {"id": "sample"}, now, b""))
            self.assertTrue(analyzing.wait(timeout=1))
            observer.wait_for_sample(now - timedelta(seconds=1), timeout=0)
            wait.assert_not_called()
            observer.wait_for_sample(now, timeout=0)
            wait.assert_called_once()
            observer.cancel("sample")
            observer.wait_for_sample(now, timeout=0)
            wait.assert_called_once()
            finish.set()

    def test_motion_and_stationary_cadence(self):
        motion = Motion()
        light, dark = frame("white"), frame("black")
        self.assertTrue(motion.sample(light, 0))
        self.assertFalse(motion.sample(dark, 1))
        self.assertTrue(motion.sample(dark, 8))
        self.assertFalse(motion.sample(dark, 52))
        self.assertTrue(motion.sample(dark, 53))
        small = normalized(light)
        with Image.open(io.BytesIO(small)) as image:
            self.assertEqual(image.size, (512, 384))
        self.assertFalse(b"private-metadata" in small)
        for invalid in (b"bad jpeg", frame("green", (769, 300))):
            with self.assertRaises(ValueError):
                normalized(invalid)

    def test_encoder_uses_memory_pipes_and_disables_audio(self):
        with patch("nex.vision.linux.subprocess.run") as run:
            encode(["ffmpeg"], [frame("red"), frame("green")], 1)
            args = run.call_args.args[0]
            self.assertIn("-an", args)
            self.assertIn("pipe:0", args)
            self.assertEqual(args[-1], "pipe:1")
            self.assertTrue(run.call_args.kwargs["input"].startswith(b"\xff\xd8"))

    def test_resource_counters_expose_only_aggregates(self):
        with (patch("nex.vision.resources.totals", side_effect=[(1048576, 0), (2097152, 2_000_000)]),
              patch("nex.vision.resources.monotonic", side_effect=[1, 3]), patch("os.cpu_count", return_value=4)):
            usage = Resources()
            self.assertIsNone(usage.sample()["cpu_percent"])
            self.assertEqual(usage.sample(), {"cpu_percent": 25, "memory_mb": 2})


class ArchiveReadiness(unittest.TestCase):
    def test_missing_or_legacy_storage_blocks_startup_and_capture(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with patch.object(Path, "read_text", return_value="CRYPT-LUKS2-" + "a"*32 + "-nex"):
            storage.require_mounts(root)
        with (patch.dict(os.environ, {"NEX_REQUIRE_LUKS2": "1"}),
              patch.object(Path, "read_text", return_value="CRYPT-LUKS1-" + "a"*32 + "-nex"),
              self.assertRaisesRegex(ValueError, "LUKS2")):
            storage.verify_startup(root)
        store = SimpleNamespace(root=root, archive=SimpleNamespace(files=SimpleNamespace(ssd=root)))
        with patch.object(storage, "encrypted", side_effect=[True, False]), self.assertRaises(ValueError):
            storage.require_encrypted(store)

    def test_verified_copy_keeps_source_and_rejects_overwrite_and_corruption(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        archive = directory / "nex"
        archive.mkdir()
        (archive / ".workspace.lock").touch()
        (archive / "evidence").write_bytes(b"synthetic")
        roots, targets = {"archive": archive}, {"archive": directory / "encrypted"}
        with patch.object(storage, "encrypted", return_value=True):
            migration.copy_or_check(roots, targets, copy=True)
            with self.assertRaises(ValueError):
                migration.copy_or_check(roots, targets, copy=True)
            (targets["archive"] / "evidence").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "comparison"):
                migration.copy_or_check(roots, targets, copy=False)
        self.assertEqual((archive / "evidence").read_bytes(), b"synthetic")
