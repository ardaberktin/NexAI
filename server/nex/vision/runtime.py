"""Optional, host-wide CPU vision worker. Image encoding cannot block the voice model's slot."""

import asyncio
from contextlib import suppress
from time import monotonic

import httpx

MODELS = {"4b": "Qwen3.5-4B-Q4_K_M.gguf", "0.8b": "Qwen3.5-0.8B-Q4_K_M.gguf"}


class CameraRuntime:
    def __init__(self, assets, runtime, profile):
        self.directory = assets / "vision"
        self.binary = assets / "live/llama-b12359/llama-server"
        self.socket = runtime / "camera-model.sock"
        self.name = MODELS.get(profile)
        self.process = self.launch = self.expiry = None
        self.client = httpx.AsyncClient(
            transport=httpx.AsyncHTTPTransport(uds=str(self.socket)),
            base_url="http://localhost", trust_env=False, timeout=55,
        )
        self.lock = asyncio.Lock()

    async def start(self):
        if not self.name:
            return False
        model = self.directory / self.name
        projector = self.directory / f"mmproj-{self.name}"
        if not all(path.is_file() for path in (model, projector, self.binary)):
            return False
        self.socket.unlink(missing_ok=True)
        self.process = await asyncio.create_subprocess_exec(
            "/usr/bin/nice", "-n", "15", str(self.binary), "--host", str(self.socket), "--no-ui",
            "--model", str(model), "--mmproj", str(projector), "--no-mmproj-offload",
            "-ngl", "0", "-t", "2", "-tb", "2", "-c", "4096", "--parallel", "1", "-lv", "1",
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
        return True

    async def ready(self):
        if not self.process or self.process.returncode is not None:
            if not self.launch or self.launch.done():
                self.launch = asyncio.create_task(self.start())
            # Cancellation must never detach a newly forked server from its owner.
            if not await asyncio.shield(self.launch):
                return None
        deadline = monotonic() + 30
        while self.process.returncode is None and monotonic() < deadline:
            try:
                if (await self.client.get("/health", timeout=1)).is_success:
                    return self.client
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.25)
        await self.stop()
        return None

    async def acquire(self):
        async with self.lock:
            if self.expiry:
                self.expiry.cancel()
            try:
                return await self.ready()
            except OSError:
                return None
            finally:
                # A request has a 55-second deadline. Release memory when sampling ends.
                self.expiry = asyncio.create_task(self.expire())

    async def expire(self):
        await asyncio.sleep(150)
        async with self.lock:
            self.expiry = None
            await self.stop()

    async def stop(self):
        if self.launch:
            with suppress(OSError):
                await self.launch
            self.launch = None
        if self.process and self.process.returncode is None:
            with suppress(ProcessLookupError):
                self.process.terminate()
            try:
                await asyncio.wait_for(self.process.wait(), 5)
            except TimeoutError:
                with suppress(ProcessLookupError):
                    self.process.kill()
                await self.process.wait()
        self.process = None
        self.socket.unlink(missing_ok=True)

    async def close(self):
        async with self.lock:
            if self.expiry:
                self.expiry.cancel()
            await self.stop()
            await self.client.aclose()
