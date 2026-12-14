# Optional services and integrations

For a Linux host with versioned releases, see [release storage](release-storage.md) for preflight checks, shared environments and rollback retention.

## Live voice

Start the archive service first. The staged x86-64 Linux configuration installs pinned CPU speech dependencies, accepts `NEX_STAGE_VULKAN=1` for an optional Vulkan llama.cpp runtime, and downloads the upstream models into your private archive.

Run from the server directory using the archive and source paths in the [server setup](../README.md). The startup override requires systemd 254 or later, including Ubuntu 24.04.

```bash
export NEX_DATA="$HOME/.local/share/nex-data"
bash deploy/stage-live-assets.sh
install -m 644 deploy/nex-live.service "$HOME/.config/systemd/user/"
install -D -m 644 deploy/nex.service.d/20-live-model-startup.conf \
  "$HOME/.config/systemd/user/nex.service.d/20-live-model-startup.conf"
systemctl --user daemon-reload
systemctl --user enable --now nex-live.service
journalctl --user -u nex-live.service -n 30
```

The recipe uses Python 3.12, a pinned PyTorch CPU wheel, and several gigabytes of downloaded assets. On other Linux architectures supply compatible dependencies and model runtimes before starting the service. Set `NEX_LIVE_DEVICE=cpu` in the unit to force CPU inference. A fresh installation stages the checksum-pinned Qwen 3.5 4B Q4_K_M weights and their F16 vision projector for chat, voice and image attachments. The projector adds 672 MB. Pass `--text-only` to the Qwen staging script to stage just the language weights. Existing installations keep their saved selection. To add Qwen to a Gemma installation, run `bash deploy/stage-qwen-3.5.sh` with the same `NEX_DATA`, then select **Qwen 3.5 · 4B** in Excalibur Model settings. Gemma 3 remains available using `bash deploy/stage-gemma.sh` under its original license. [Qwen model license](https://huggingface.co/Qwen/Qwen3.5-4B) · [GGUF build](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF)

The override starts the live service with the archive and keeps its startup queued while the archive retries, such as when Tailscale is still starting at boot. Existing installations can install the override with the same `install -D` command and reload systemd.

If the managed model cannot start, Nex reports a model failure while the archive stays accessible. Managed mode is recorded in `$NEX_DATA/live-model`. To retire the managed service, remove the startup override, reload systemd, disable and stop `nex-live.service`, and remove the marker to return to the archive's configured model route.

The voice service shares the archive’s account registry and certificate on TCP 8767. It uses Nemotron with Sherpa-ONNX for streaming recognition, Silero and Smart Turn for turn detection, Kokoro for English speech, and EMA for Turkish speech. The model supervisor serves language requests on a private Unix socket. The archive still needs FFmpeg and Whisper for background transcription.

Live can ask the local Whisper decoder to check a possible service-name transcription. This uses the
same captured audio and accepts a second transcript only when its context agrees and it contains the
service name. To enable the check, place the CPU `whisper-cli` at
`$NEX_DATA/assets/whisper-cpp-1.9.5-fast/bin/whisper-cli` and `ggml-small-q5_1.bin` at
`$NEX_DATA/assets/whisper-cpp-1.9.5/models/ggml-small-q5_1.bin`. Set `NEX_WHISPER_ASSETS` in
the Live service environment if these directories are staged under a different root. A missing model
or a decoder timeout leaves the streaming service-name transcript available.
The model's SHA-256 is `ae85e4a935d7a567bd102fe55afc16bb595bdb618e11b2fc7591bc08120411bb`.
[whisper.cpp v1.9.5](https://github.com/ggml-org/whisper.cpp/releases/tag/v1.9.5) · [Pinned model file](https://huggingface.co/ggerganov/whisper.cpp/blob/0b364b566045a405be7225ee1e415a073e04da77/ggml-small-q5_1.bin)

For private semantic memory in Live, stage the weights once using the [archive setup](../README.md#enable-multilingual-private-memory). Install the same memory requirements in the separate Live environment, then restart both services. The staging script provides uv for that environment.

```bash
"$HOME/.local/share/nex-live/uv" pip install --python "$HOME/.local/share/nex-live/venv/bin/python" -r deploy/live-requirements.txt -r requirements-memory.txt
```

## Accounts

From the server source directory, run either command and follow the printed browser instructions. If running over SSH, forward loopback port 8627 from the browser machine to the server during authorization.

```bash
python3 -m nex --data "$NEX_DATA" connect google --client /path/to/desktop-oauth-client.json
python3 -m nex --data "$NEX_DATA" connect ticktick
python3 -m nex --data "$NEX_DATA" connections
```

Google requires a Desktop OAuth client in a project with Gmail and Google Calendar enabled. TickTick setup prompts for your own app credentials. Keep provider credentials and OAuth files outside Git. Inference is local. Enabled web, weather, account, or notification tools contact external providers as needed.

## Apple push notifications

For remote iPhone goal and clock alerts, use a push-enabled iOS build signed with your team and a matching APNs provider key. Install `cryptography` in the Python environment running the archive service and use curl with HTTP/2 support. In the private archive’s `apns/` directory, store the key as `key.p8` and create `config.json`:

```json
{
  "environment": "development",
  "team_id": "YOURTEAMID",
  "key_id": "YOURKEYID",
  "topic": "org.example.nex"
}
```

Use real Apple IDs and the iOS bundle identifier you built. Use `production` for a production APNs entitlement and build setting. Give both files mode `600` and the directory mode `700`. Restart the archive service and enable notifications on your signed-in iPhone.
