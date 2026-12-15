"""Dedicated camera inference uses one local worker across all workspaces."""

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from nex.live.dialogue import Dialogue
from nex.vision.priority import vision_text
from nex.vision.runtime import CameraRuntime


class DedicatedCameraTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.camera = CameraRuntime(self.root, self.root, "4b")
        self.addAsyncCleanup(self.camera.close)
        self.dialogue = Dialogue(None, "/interactive", "/paired")
        self.addAsyncCleanup(self.dialogue.close)
        self.dialogue.complete = AsyncMock(return_value="output")
        self.dialogue.local.get = AsyncMock(side_effect=AssertionError("interactive model received a camera frame"))
        for client in (self.camera.client, self.dialogue.mac):
            client.get = AsyncMock(return_value=Mock(is_success=True, json=lambda: {"modalities": {"vision": True}}))

    def create_assets(self):
        self.camera.binary.parent.mkdir(parents=True)
        self.camera.binary.touch()
        self.camera.directory.mkdir()
        for name in (self.camera.name, f"mmproj-{self.camera.name}"):
            (self.camera.directory / name).touch()

    async def test_no_assets_uses_paired_mac_without_touching_interactive_model(self):
        self.assertEqual(await vision_text(self.dialogue, [], 100, camera=self.camera), "output")
        self.assertIs(self.dialogue.complete.await_args.args[0], self.dialogue.mac)
        self.assertIsNone(self.camera.process)

    async def test_single_worker_local_socket_shutdown_and_reuse(self):
        self.create_assets()
        process = SimpleNamespace(returncode=None, wait=AsyncMock(), terminate=Mock())
        with patch("asyncio.create_subprocess_exec", return_value=process) as spawn:
            await asyncio.gather(self.camera.acquire(), self.camera.acquire())
            self.assertEqual(await vision_text(self.dialogue, [], 100, camera=self.camera), "output")
        self.assertIs(self.dialogue.complete.await_args.args[0], self.camera.client)
        self.dialogue.mac.get.assert_not_awaited()
        spawn.assert_awaited_once()
        args = spawn.await_args.args
        self.assertEqual(args[args.index("--host") + 1], str(self.root / "camera-model.sock"))
        self.assertIn("--no-mmproj-offload", args)
        await self.camera.stop()
        process.terminate.assert_called_once()
        process.wait.assert_awaited_once()

    async def test_foreground_work_does_not_starve_the_dedicated_worker(self):
        with patch.object(self.camera, "acquire", return_value=self.camera.client):
            self.dialogue.enter()
            self.dialogue.priority.text_activity(1)
            async with self.dialogue.background_slot:
                self.assertEqual(await vision_text(self.dialogue, [], 100, camera=self.camera), "output")
            self.dialogue.complete.assert_awaited_once_with(self.camera.client, [], 100, temperature=0, thinking=False)
            self.camera.client.get.return_value = Mock(is_success=False)
            self.assertEqual(await vision_text(self.dialogue, [], 100, camera=self.camera), "")
            self.dialogue.mac.get.assert_not_awaited()

    async def test_voice_start_during_launch_does_not_discard_the_observation(self):
        self.create_assets()
        starting, release = asyncio.Event(), asyncio.Event()
        process = SimpleNamespace(returncode=None, wait=AsyncMock(), terminate=Mock())

        async def launch(*args, **kwargs):
            starting.set()
            await release.wait()
            return process

        with patch("asyncio.create_subprocess_exec", side_effect=launch):
            task = asyncio.create_task(vision_text(self.dialogue, [], 100, camera=self.camera))
            await asyncio.wait_for(starting.wait(), 1)
            self.dialogue.enter()
            release.set()
            self.assertEqual(await asyncio.wait_for(task, 1), "output")
            await self.camera.close()
        process.terminate.assert_called_once()
        self.assertIsNone(self.camera.process)
