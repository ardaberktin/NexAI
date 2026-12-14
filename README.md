# Nex

Nex is a self-hosted AI assistant and audio journal for Mac, iPhone, and Apple Watch. Its native apps connect to a Linux server on your Tailscale network. Nex runs its assistant models locally and uses the data and tools you enable to answer questions, recall recordings, and run scheduled goals.

- **Hosted accounts** let multiple users connect to one server with separate archives, workspace data, and integrations.
- **Chat and voice** share a model-driven tool flow. Start a live conversation or record a question for later.
- **Recordings and Daybook** keep time-stamped audio, searchable transcripts, editable notes, and source citations. Devices can queue audio offline and upload when they reconnect.
- **Goals and workspace tools** support scheduled check-ins, local alarms and timers, and optional public web, weather, Gmail, Google Calendar, and TickTick access.
- **[Pages](docs/pages.md)** are private HTML, CSS and JavaScript apps. Create one with Nex or edit its code on Mac and iPhone.
- **MCP servers** add tools to Chat, approved voice requests, and scheduled goals. [Connect a server](server/README.md#connect-an-mcp-server).
- **Private answers** use device-bound biometric approval and stay in the unlocked workspace. Voice recognition is separate from authentication.

## Get started

| Component | Platform | Source release asset | Setup |
| --- | --- | --- | --- |
| Nex Server | Linux with Python 3.12 and Tailscale | `nex-server-source.tar.gz` | [Server setup](server/README.md) |
| Nex for Apple devices | macOS, iOS, and watchOS | `nex-apple-source.zip` | [Apple build and sign-in](apple/README.md) |

Download either source asset from **Releases** or clone this repository. On a fresh Ubuntu 24.04 host already connected to Tailscale, run `bash deploy/install.sh` from the `server` directory. Paste the printed server link into Nex on a Mac or iPhone and choose a username and password. Hosts with a trusted HTTPS certificate can also offer [browser setup](server/README.md#create-the-first-owner-account). The server provisions encrypted storage automatically and reopens it after a restart. Account creation needs no SSH connection or separate storage password.

The host retains a private unlock key. Back it up separately from the encrypted files. Someone controlling the server can access its data. [Storage, upgrades and recovery](server/deploy/managed-storage.md)

Build the Apple apps with Xcode. Live conversation and archive transcription have separate model and runtime requirements.

## Repository guide

| Path | Contents |
| --- | --- |
| [`apple/`](apple/) | SwiftUI apps, Xcode schemes, Watch relay, and the local voice capture package |
| [`server/`](server/) | Python archive API, live voice service, model and tool execution, tests, and deployment examples |
| [`docs/`](docs/) | Architecture and the assistant behavior contract |
| [`scripts/`](scripts/) | Source release packaging |

Start with the [architecture](docs/architecture.md) to trace how a request moves through Nex. Read [AGENTS.md](AGENTS.md), the [assistant contract](docs/assistant-contract.md), and the [contribution guide](CONTRIBUTING.md) before changing the project.

Project source is available under the [MIT License](LICENSE). [Third-party dependencies and models](THIRD_PARTY_NOTICES.md) carry their own terms. For private vulnerability reporting, see [SECURITY.md](SECURITY.md).
