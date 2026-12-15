import asyncio
import importlib.util
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from nex.store import Store


@unittest.skipUnless(importlib.util.find_spec("httpx"), "requires the live HTTP client")
class ModelRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from nex.live.model_runtime import ModelRuntime
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.model = ModelRuntime(root, root, root / "live-model")
        self.model.weights.touch()
        (root / "qwen.gguf").touch()
        self.start = AsyncMock(side_effect=self.start_model)

    async def start_model(self):
        await asyncio.sleep(0)
        self.model.device = "Vulkan"
        process = SimpleNamespace(returncode=None)
        process.terminate = lambda: setattr(process, "returncode", 0)
        process.wait = AsyncMock(return_value=0)
        self.model.process = process

    async def test_legacy_selection_starts_gemma_and_rejects_qwen(self):
        self.model.marker.write_text("qwen\n")
        self.model.start = self.start
        async with self.model.running():
            self.assertEqual(self.model.marker.read_text(), "gemma\n")
            status = self.model.status()
            self.assertEqual(status["active"], "gemma")
            self.assertEqual([item["id"] for item in status["models"]], ["gemma"])
            with self.assertRaises(ValueError):
                await self.model.select("qwen")
        self.start.assert_awaited_once()

    def test_fresh_qwen_only_install_uses_the_staged_model_and_respects_saved_selection(self):
        self.model.weights.unlink()
        (self.model.assets / "Qwen3.5-4B-Q4_K_M.gguf").touch()
        self.model.mark_managed()
        self.assertEqual(self.model.marker.read_text(), "qwen-3.5-4b\n")
        self.model.weights.touch()
        self.model.marker.write_text("gemma\n")
        self.model.mark_managed()
        self.assertEqual(self.model.selected_id, "gemma")

    async def test_idempotent_requests_share_the_process(self):
        self.model.start = self.start
        first, second = await asyncio.gather(self.model.select("gemma"), self.model.select("gemma"))
        self.addAsyncCleanup(self.model.stop)
        self.assertEqual(first, second)
        self.assertEqual(first["active"], "gemma")
        self.start.assert_awaited_once()

    async def test_all_start_profiles_bound_prompt_cache_without_reducing_context(self):
        for folder in (self.model.assets, self.model.assets / "vulkan"):
            binary = folder / "llama-b12359" / "llama-server"
            binary.parent.mkdir(parents=True)
            binary.touch()
        self.model.ready = AsyncMock(side_effect=[False, False, False, True])
        self.model.stop = AsyncMock()
        with (self.assertLogs("nex.live.model_runtime", level="WARNING"),
              patch.dict("os.environ", NEX_LIVE_CONTEXT="12288", NEX_LIVE_DEVICE="auto"),
              patch("asyncio.create_subprocess_exec", new_callable=AsyncMock) as launch):
            launch.return_value = SimpleNamespace(returncode=1)
            await self.model.start()
        self.assertEqual(launch.await_count, 4)
        for call, size in zip(launch.await_args_list, ("12288", "4096") * 2, strict=True):
            args = call.args
            self.assertEqual(args[args.index("-c") + 1], size)
            self.assertEqual(args[args.index("--cache-ram") + 1], "512")
            self.assertEqual(args[args.index("--ctx-checkpoints") + 1], "4")

    async def test_staged_qwen_can_be_selected_and_restored_on_restart(self):
        from nex.live.model_runtime import ModelRuntime
        weights = self.model.assets / "Qwen3.5-4B-Q4_K_M.gguf"
        weights.touch()
        self.model.start = self.start
        self.model.mark_managed()
        self.assertEqual(self.model.marker.read_text(), "gemma\n")

        status = await self.model.select("qwen-3.5-4b")
        self.addAsyncCleanup(self.model.stop)
        self.assertEqual(status["active"], "qwen-3.5-4b")
        self.assertEqual(self.model.marker.read_text(), "qwen-3.5-4b\n")

        restarted = ModelRuntime(self.model.assets, self.model.socket.parent, self.model.marker)
        restarted.mark_managed()
        self.assertEqual(restarted.current_spec().path, weights)
        self.assertTrue(restarted.current_spec().reasoning)

    async def test_missing_gemma_fails_even_with_qwen_installed(self):
        self.model.weights.unlink()
        with self.assertRaisesRegex(RuntimeError, "Missing Excalibur model weights"):
            async with self.model.running():
                self.fail("The managed runtime must report a failed startup.")
        self.assertIsNone(self.model.status()["active"])
        self.assertFalse(self.model.status()["models"][0]["available"])
        self.assertEqual(self.model.marker.read_text(), "gemma\n")

    async def test_gemma_start_failure_is_reported_without_a_second_model_attempt(self):
        self.model.start = AsyncMock(side_effect=RuntimeError("Gemma could not start"))
        with self.assertRaisesRegex(RuntimeError, "Gemma could not start"):
            async with self.model.running():
                self.fail("The managed runtime must report a failed startup.")
        self.model.start.assert_awaited_once()
        self.assertIsNone(self.model.status()["active"])


@unittest.skipUnless(importlib.util.find_spec("httpx"), "requires the live HTTP client")
class ForegroundPriorityTests(unittest.IsolatedAsyncioTestCase):
    async def test_archive_thinking_setting_reaches_the_warm_model_template(self):
        from nex.live.daybook_socket import daybook_socket
        from nex.live.dialogue import Dialogue
        from nex.model_context import ModelMessages
        from nex.models import Engines

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bridge.sock"
            dialogue = SimpleNamespace(background_text=AsyncMock(return_value="Generated result"))
            engines = Engines(None, Path(directory) / "runtime", live_socket=path)
            async with daybook_socket(path, dialogue):
                for enabled in (True, False):
                    messages = ModelMessages([{"role": "user", "content": "Question"}], thinking=enabled)
                    result = await asyncio.to_thread(engines.generate_warm, messages, 100)
                    forwarded, limit = dialogue.background_text.await_args.args
                    options = Dialogue.request(forwarded, limit, thinking=not enabled)
                    self.assertEqual(result, "Generated result")
                    self.assertEqual(options["chat_template_kwargs"]["enable_thinking"], enabled)
                    self.assertEqual(options.get("reasoning_budget_tokens"), 50 if enabled else None)

    async def test_audio_holds_background_work_without_restarting_the_current_writer(self):
        from nex.live.dialogue import Dialogue
        from nex.live.voice_priority import VoicePriority

        priority = VoicePriority()
        bridge = Dialogue(None, "/unused", None, priority=priority)
        self.addAsyncCleanup(bridge.close)
        bridge.complete = AsyncMock(return_value="completed")
        priority.update("turn", True)
        priority.audio("first", True)
        priority.update("turn", False)
        self.assertFalse(priority.busy.is_set())
        self.assertFalse(priority.idle.is_set())
        background = asyncio.create_task(bridge.background_text([], 10))
        await asyncio.sleep(0)
        bridge.complete.assert_not_awaited()
        priority.audio("second", True)
        priority.audio("first", False)
        self.assertFalse(priority.idle.is_set())
        priority.audio("second", False)
        self.assertEqual(await asyncio.wait_for(background, 1), "completed")
        bridge.complete.assert_awaited_once()

    async def test_pickup_preempts_other_workspace_background_until_all_voice_activity_finishes(self):
        from nex.live.dialogue import Dialogue
        from nex.live.voice_priority import VoicePriority

        priority = VoicePriority()
        owner, guest, bridge = [Dialogue(None, "/unused", None, priority=priority) for _ in range(3)]
        for dialogue in (owner, guest, bridge):
            self.addAsyncCleanup(dialogue.close)
        started, paused, resume = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def background(*args, **kwargs):
            if started.is_set():
                return "resumed"
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                paused.set()

        async def decision(*args, **kwargs):
            await resume.wait()
            return "1"

        bridge.complete, guest.complete = background, decision
        background_task = asyncio.create_task(bridge.background_text([], 10))
        await asyncio.wait_for(started.wait(), 1)
        pickup = asyncio.create_task(guest.classify([], limit=1))
        await asyncio.wait_for(paused.wait(), 1)
        owner.enter()
        owner.enter()
        resume.set()
        self.assertEqual(await pickup, "1")
        guest.leave()
        self.assertFalse(bridge.idle.is_set())
        self.assertFalse(background_task.done())
        owner.leave()
        self.assertEqual(await asyncio.wait_for(background_task, 1), "resumed")

    async def test_standby_classifier_preempts_background_and_preserves_an_overlapping_voice_turn(self):
        from nex.live.dialogue import Dialogue
        with tempfile.TemporaryDirectory() as path:
            dialogue = Dialogue(Store(path, 0, 2**20), Path(path) / "model.sock", None)
            self.addAsyncCleanup(dialogue.close)
            started, release = asyncio.Event(), asyncio.Event()

            async def complete(*_args, **_kwargs):
                started.set()
                await release.wait()
                return "YES"

            dialogue.complete = complete
            decision = asyncio.create_task(dialogue.classify([]))
            await asyncio.wait_for(started.wait(), 2)
            self.assertFalse(dialogue.idle.is_set())
            dialogue.enter()
            release.set()
            self.assertEqual(await decision, "YES")
            self.assertTrue(dialogue.become_busy.is_set())
            dialogue.leave()
            self.assertTrue(dialogue.idle.is_set())
