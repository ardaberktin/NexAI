# Nex Server

Nex Server is the Linux component for model-backed Chat, the shared audio archive, scheduled goals, and optional streaming voice. The server runs independently of the Apple source tree. See the [architecture](../docs/architecture.md) for the request flow.

## Requirements

- A Linux host, a non-root service account, Python 3.12 with SQLite FTS5, OpenSSL, and Bubblewrap. The production listeners use Linux interface binding and the model and Python sandboxes use Linux namespaces. A Linux VM can run the server on a Mac.
- Tailscale installed at `/usr/bin/tailscale`, joined to the same tailnet as your Apple devices, using the Linux `tailscale0` interface. If you use tailnet grants or ACLs, allow only users’ trusted devices to access TCP 8765 and, for live voice, 8767.
- Disk space for the archive and the models you choose. Install the pinned assistant dependencies in the archive service's Python environment. Speech and multilingual memory have additional local runtimes.

For example, on Ubuntu 24.04 install `python3 python3-venv bubblewrap openssl ca-certificates curl` with apt, then install and connect [Tailscale](https://tailscale.com/kb/1031/install-linux). Verify that `tailscale ip -4` returns the server’s tailnet address.

## Quick start

On a fresh Ubuntu 24.04 server connected to Tailscale, run this once from the extracted `server` directory as the Linux service user.

```bash
bash deploy/install.sh
```

The [installer](deploy/README.md#fresh-ubuntu-2404-host) sets up the archive, local key, encrypted filesystem and startup services. Host package installation and enabling startup may need administrator permission. No extra disk, partitions or swap configuration are needed. The account password is independent of storage encryption. See [key backups, service recovery and upgrades](deploy/managed-storage.md). Existing servers keep their archives and use the upgrade procedure instead.

## Create the first owner account

1. On your Mac or iPhone, connect to the same Tailscale account that owns the host. Paste the printed `nex://` link in Nex. You can also open the setup URL in a browser if the host has a [trusted HTTPS name](deploy/README.md#fresh-ubuntu-2404-host).
2. Choose a username and one strong account password. On Apple devices finish Touch ID or Face ID enrollment. Existing owners sign in as usual. An authorized, untagged Tailscale device can claim an unowned server once. Tagged hosts require an explicitly configured owner ID.
3. Add other accounts in **Settings → Nex Account → Manage Users**. Give each member the server link. Use `bash deploy/install.sh --links` to display your links again on the host.

The pinned Apple link works without a public certificate. Browser setup needs a trusted certificate for the configured name. Never bypass certificate warnings. The setup site does not expose the admin console. Live speech and local model assets are [optional server components](deploy/README.md).

## Manual archive service for existing operators

This low-level path expects operator-provided storage and does not install managed encryption. For new installations use Quick start above.

Run these commands from the directory containing this README, whether you cloned the monorepo or unpacked the server asset.

```bash
export NEX_DATA="$HOME/.local/share/nex-data"
export NEX_RUNTIME="${XDG_RUNTIME_DIR:?Run this from a Linux user session}/nex"

python3.12 -m venv --system-site-packages "$HOME/.local/share/nex-server/venv"
source "$HOME/.local/share/nex-server/venv/bin/activate"
python -m pip install -r requirements-assistant.txt

python3 -m nex --data "$NEX_DATA" init --audio-quota-gib 48 --min-free-gib 2
python3 -m nex --data "$NEX_DATA" provision-tailnet
python3 -m nex --data "$NEX_DATA" serve --runtime "$NEX_RUNTIME"
```

Initialization generates the loopback console key. Running it again preserves the existing access file and storage limits. The archive service creates its SQLite schemas and working directories when it starts.

For locale-aware alphabetical comparisons in conversation, install your distribution's PyICU binding in the same Python environment. Ubuntu 24.04 provides `python3-icu` for the system Python used above. On compatible Python 3.12 hosts, `python -m pip install icukit-pyicu==78.3.1` is a self-contained alternative. Install one binding. The optional wheel includes about 65 MB of ICU libraries and data and can be installed from an offline wheelhouse. Nex uses ICU locally for English and Turkish ordering. A server without the binding can still verify English A–Z labels and uses its local model for other alphabets. [ICU collation](https://unicode-org.github.io/icu/userguide/collation/) · [Wheel platforms and licenses](https://pypi.org/project/icukit-pyicu/78.3.1/)

### Legacy host-only setup

The operator-only `setup.sock` remains available to existing Unix-socket deployments. Older clients may also use an expiring setup link issued by the host. Neither is required by the managed app setup.

## Open the admin console

From the client Mac, open an SSH tunnel to the server’s loopback console. Replace the SSH target with your user and server address.

```bash
ssh -N -L 127.0.0.1:8766:127.0.0.1:8766 user@your-linux-host
```

Open <http://127.0.0.1:8766> while that tunnel runs. On the server, run `python3 -m nex --data "$NEX_DATA" admin-key` from the server source directory to get the console key. Keep it private.

## Configure Chat and transcription

Use the console’s **Models** panel. Place the runtimes and weights under `$NEX_DATA/assets/` and select their relative paths. Install executables and any sibling shared libraries from the same compatible build. [Example asset layout](deploy/models.example.json)

| Feature | Assets |
| --- | --- |
| Chat, model-written notes, and scheduled model work | [llama.cpp](https://github.com/ggml-org/llama.cpp) `llama-server` and a compatible instruction-tuned GGUF, such as [Qwen 3.5 4B GGUF](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF) |
| Archive transcription | Executable [FFmpeg](https://ffmpeg.org/) with AAC support, [whisper.cpp](https://github.com/ggml-org/whisper.cpp) `whisper-cli`, and a multilingual Whisper model such as `ggml-small.bin` |
| Recorded voice synthesis | Optional [Piper](https://github.com/OHF-Voice/piper1-gpl) executable with voice ONNX and matching JSON metadata |

Mac and iPhone read-aloud can use the authenticated Live service on port 8767 when a local archive voice is unavailable. It renders the requested text with English Kokoro or Turkish EMA and returns audio without saving the text. A paired Watch can request audio for its own completed recording through its iPhone.

Start with zero GPU layers for CPU inference. Keep the archive and search available while staging models. Chat needs a working model to reply, and transcription needs its own assets even if live speech is running.

The managed Live model shares its service memory budget with speech and other active work.
Nex caps llama-server's reusable prompt cache at 512 MiB and keeps up to four context checkpoints
per slot on both Vulkan and CPU. These limits preserve the configured context window. If Chat
slows down after repeated searches, check the service's memory pressure and throttling counters
alongside model health. A healthy listener can still miss a generation deadline.

## Enable multilingual private memory

Full-text search covers eligible facts across each account's archive immediately. To add English/Turkish semantic matching, install the CPU runtime in the archive environment and stage the model once on the host. Both services read the shared weights. Each account's index stays in its own database.

```bash
python -m pip install -r requirements-memory.txt
python -m nex.stage_memory_model "$NEX_DATA/assets"
```

For an offline installation, supply a local wheelhouse to pip and pass `--source /path/to/files` to the staging command. It accepts `model.onnx` and `tokenizer.json` from the pinned multilingual MiniLM release (about 480 MB in total) and verifies both SHA-256 digests. Runtime inference reads only staged files. Restart the archive service after staging. New and edited facts are indexed when saved. Existing facts are indexed in small batches after startup and during searches. Interrupted indexing resumes from the rows still missing the pinned revision. [MiniLM model and license](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2/tree/e8f8c211226b894fcb81acc59f3b34ba3efd5f42)

## Enable PDF generation

Install the PDF dependencies in the Python environment that runs the archive service.

```bash
python3.12 -m pip install -r requirements-pdf.txt
```

The included service uses the virtual environment created above. Install optional PDF and push dependencies in that same environment. If you already run Nex from a different environment, install the assistant requirements there and retain its interpreter in the service override. The archive adds the PDF storage table on startup.

Ask Nex to create a PDF in Chat, or include the PDF format and layout in a goal's instructions. The Mac
and iPhone apps can open, save, and share the result from **Library → Files**. A PDF produced by or attached to a
goal also appears in that goal's **Artifacts**. The renderer provides single-column reports and two-column
newspapers with embedded fonts for English and Turkish. It checks page geometry, text, and rasterized output
before publishing a file.

## Manage accounts and devices

Open **Settings → Nex Account** to share the reusable server link. Use **Manage Users** to add other accounts. Give each user their own credentials through a trusted channel.

**Nex Account** lets users rename themselves, change their password and sign out other devices. The owner can appoint administrators. Administrators can create and rename member accounts, reset member passwords, disable or restore access, and set audio limits. Disabling an account signs its devices out and preserves its archive. Additional accounts keep separate archives under `$NEX_DATA/users/` and use server-side models. The host console continues to manage the original archive and shared model configuration.

Use **Settings → Nex Account → Reset My Data** and confirm with your current password to permanently erase your personal server archive and saved connections. Nex clears your pending recording queue on the Mac or iPhone that submitted the reset and signs this account out on every device. The archive and live voice services briefly restart. Sign back in with the same account to open the empty workspace. Queued recordings from before the reset stay out of the new workspace.

An account can have one active Mac session and one active iPhone session. Signing in on another device of the same type revokes the previous session. Device sessions expire after 90 days. Apple Watch follows its iPhone's account. The service user can also manage accounts from the Linux terminal for host-side setup and recovery:

```bash
python3 -m nex --data "$NEX_DATA" account create alice --owner
python3 -m nex --data "$NEX_DATA" account server-link
python3 -m nex --data "$NEX_DATA" account list
python3 -m nex --data "$NEX_DATA" account reset-password alice
```

As an alternative to browser setup, run `python3 -m nex --data "$NEX_DATA" account setup-link` as the server user. That private, single-use link lets you create the owner directly in the Nex app and expires after 30 minutes.

## Run as user services

The included unit templates expect this source directory at `~/.local/share/nex-server/server` and your archive at `~/.local/share/nex-data`. Place the source there, or edit both templates for your paths and Python installation. Stop the foreground process before starting the unit. Use `sudo loginctl enable-linger "$(id -un)"` if the service should run after you log out.

```bash
install -d -m 700 "$HOME/.config/systemd/user"
install -m 644 deploy/nex.service "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable --now nex.service
journalctl --user -u nex.service -n 30
```

See [Live voice and optional integrations](deploy/README.md) for the second service and account configuration.

## Check a connection

Open **Settings → Connected Accounts** or choose **Refresh connection status** to test read access.
Nex checks Gmail message metadata, the Calendar list and primary events endpoints, and the TickTick
project list. A successful check can return zero items. Ordinary status requests use the most recent
result and show **Not verified** when a successful check is more than five minutes old.

**Reconnect needed** means the service rejected authorization or the session expired without a way to
renew it. Use **Reconnect Google** for the sign-in shared by Gmail and Google Calendar. **Access denied**
can affect a single service. Check its permissions. For **Temporarily unavailable**, retry later.
After restoring access, use **Run now** on an affected goal to get a new report. Successful reads let
Nex retire obsolete access warnings from goal memory. Earlier reports remain in history.

## Allow writes to a connected account

In Nex on Mac or iPhone, unlock the workspace and open **Settings → Connected Accounts**. Expand a connected
account, turn on **Allow write access**, and approve the requested permission in your browser. Gmail can send a
plain-text message to one recipient, Google Calendar can create events on your primary calendar, and TickTick can
create tasks and complete an exact task match in the Inbox or a named list.

Existing connections start read-only. Enable **Allow writes in scheduled goals** for each account you want goals to
write to. Nex checks that the request authorizes the change and makes at most one write attempt per connected account
per request or scheduled run. Turning off write access in Nex stops further writes
through that connection. To remove the provider's grant, revoke Nex in your Google or TickTick account settings.

## Connect an MCP server

On Mac or iPhone, unlock Nex and open **Settings → MCP Servers → Add MCP Server**. Enter a name and the server's
MCP endpoint URL. Choose **Streamable HTTP** or **Legacy HTTP with SSE** according to the server's documentation.
If it requires authentication, enter a bearer token or add the provider's HTTP headers. **Connect** discovers
the available tools and shares the connection with your other signed-in device. Use **Refresh Tools** after
the provider changes its catalog. Pause a connection with **Enabled**, or remove it to delete its saved settings.

Opening **MCP Servers** or choosing **Refresh connection status** checks discovery on enabled servers.
The check leaves the saved catalog and permissions intact. It does not run a tool. Individual tools
can require further authorization even when discovery succeeds.

Open a connection to set access for each tool. **Read only** permits calls to tools the server marks
read-only. **Write only** permits explicitly requested changes through tools that may write. **Read & write**
grants both permissions, and **Off** disables the tool. Tools marked read-only start with read access.
Tools that may write require opt-in, including for existing connections. Nex checks the server's tool
metadata again before each call. The server ultimately controls how a tool behaves.

To use read tools in a scheduled goal, turn on **Allow read-only tools in goals** for the connection.
To let a goal make changes, grant write access to the relevant tool, then turn on **Allow writes in goals**
for that tool. Describe the change in the goal. Nex records attempted scheduled writes in the goal’s
activity and keeps a receipt so it can avoid replaying the same run after an interruption.

Nex runs its model through a local socket and advertises no MCP sampling capability. Before using a custom
MCP tool, the local model reviews its declared operation and input schema. Nex permits a specific data
lookup or service action, caches the decision for that account and definition, and checks the live catalog
again at dispatch. A tool offering model processing, an unrestricted proxy, or an unclear operation needs
an operator-isolated local endpoint. This also applies to scheduled use and saved approval cards.
External providers control their own implementations. Use a trusted provider for permitted data operations.

The Nex server makes requests to the configured endpoint. Direct connections support public HTTPS and
operator-configured loopback endpoints. For an MCP server that runs as a local command over stdio, run a
stdio-to-HTTP bridge on the Nex host under a separate service identity. Bind it to `127.0.0.1` or `::1`.
The host operator can authorize its exact endpoint by placing `mcp-loopback.json` in the intended account's
private archive directory. Its contents are a JSON array of URLs, for example
`["http://127.0.0.1:8123/mcp"]`. Add that same URL in Settings. The owner archive lives at the data root.
Member archives live under `users/<account-id>/`. Use provider-issued credentials or an authenticated bridge
for services that require OAuth sign-in.

For an MCP tool that performs inference, stage its weights on a host you control and disable the
tool process's outbound network access. Register its bridge in the same file using an explicit local
inference entry, for example `[{"url":"http://127.0.0.1:8123/mcp","local_inference":true}]`.
This setting applies only to that exact loopback endpoint and account. The original URL-string format
continues to support ordinary tools. Per-tool read, write, and scheduled permissions apply to both formats.

## Maintain and verify

- Back up the entire private archive with Nex stopped or take a consistent filesystem snapshot. Include any externally configured SSD audio directory. Include `accounts.sqlite` and the account archives under `users/`. Keep backups and account credentials outside the source checkout.
- If Tailscale recreates `tailscale0` with the same IP, Nex restarts its archive and live voice listeners once the replacement interface can bind that address. Clients keep their existing server link and device credentials.
- The server uses a pinned self-signed certificate for the current tailnet IP. If the certificate expires or the IP changes, provision the current identity, restart both services, and give users a new server link. Drain device queues before a planned certificate change. For same-IP renewal, stop both services and move the old identity directory under `tailnet-tls/` to a private backup before running `provision-tailnet`.
- Check that the console opens through SSH, sign in on a client, test Chat, and upload a short recording. Enable Live Conversation separately and try it on a physical device.
- Run `python3.12 -m pip install -r requirements-test.txt` in a development virtual environment and `python3.12 -m unittest discover -s tests -v` from this directory. Tests that require Bubblewrap or other Linux-specific facilities can skip on macOS.

## Local images and interactive browsing

On Ubuntu 24.04 x86-64, activate the archive service environment, set `NEX_DATA` to the initialized host directory and run the following once. Install unzip, Bubblewrap and Chromium's system libraries on the host. Review the [upstream terms](../THIRD_PARTY_NOTICES.md) before staging assets.

```bash
python3.12 -m pip install -r requirements-studio.txt
bash deploy/stage-studio.sh
```

The installer downloads the CPU runtime, DreamShaper LCM Q5_1, a tiny decoder and Chromium. Runtime inference stays offline. All accounts use the host's `assets/studio-v1` directory for these shared models. Set `NEX_STUDIO_ASSETS` in the installer and service environments to use a different directory. The image model runs once per request in a separate network namespace with four CPU threads and a 155-second deadline. It produces a 512 × 512 PNG. Concurrent attempts receive a busy result. The optional decoder reduces CPU time. If absent, the original decoder runs.

Uploaded pictures are resized and re-encoded. Images created in Chat follow their private message's retention and deletion rules. Avatar previews run separately. Animated designs use the existing local language model with structured output. Portraits use a single offline Studio render and Pillow for all styles. No prompt or unapproved result goes into Chat or the avatar library.

The account's privacy database stores approved images and animation designs independently of Chat. A replacement or reset moves the previous custom avatar into history. History remains available until the user deletes it or resets the workspace. The private inbox can include changed avatar data on its existing refresh. No additional services, model downloads or library installations are required on a host with Studio installed.

The Chat browser renders public reading pages in a fresh, network-isolated Chromium process. The parent mediates public HTTPS document reads and limited same-host resources through the existing address checks. Form submissions, authentication and downloads are outside this browser's scope. One interactive browser runs at a time per archive process. Concurrent visits or hosts without Chromium use structured page reads. A search consults public indexes, deduplicates and ranks results locally, and checks up to 12 pages concurrently. Index snippets may remain when a site cannot be opened.

### Optional private cameras and check-ins

Use [managed storage](deploy/managed-storage.md) or your own verified LUKS2 filesystems for capture.
See the [camera operations guide](../docs/vision.md) for installation, model checks and device controls.
