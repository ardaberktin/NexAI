# Nex architecture

One Linux Nex host serves multiple accounts. Each account has its own archive and can connect a Mac and an iPhone. Apple Watch uses the iPhone as its relay. The server stores the archives and executes tools. The Apple apps own capture, presentation, and device-local permissions.

## Runtime topology

```text
Mac and iPhone ── pinned HTTPS :8765 ── Nex archive API ── SQLite / FTS5 and audio
              └── pinned live :8767 ── Nex voice service ── local model and speech runtimes
Apple Watch ── WatchConnectivity ── iPhone
Admin browser ── SSH tunnel ── server loopback console :8766
Owner setup ── pinned Apple client or trusted HTTPS :8765 ── local Tailscale identity
```

The production app listeners bind to the Tailscale IPv4 address and Linux interface. The server link supplies the certificate fingerprint. Account sign-in issues a revocable device credential, and a separate biometric challenge-response unlocks private workspace routes. Recorded voice identification supplies a speaker label. Optional integration calls go to their providers when tools run.

## Request flow

| Surface | Entry points | What happens |
| --- | --- | --- |
| Typed Chat | `apple/Nex/ArchiveAccess.swift`, `server/nex/http_api.py`, `server/nex/privacy/public.py` | Build a turn with request, history and device time. Plan tools, check disclosure policy, then compose from completed tool results or queue a private request. |
| Live voice | `apple/Nex/LiveConversation.swift`, `server/nex/live/service.py`, `server/nex/live/session.py` | Stream audio, recognize turn boundaries, transcribe, and reuse the planner and composer through `live/public_reply.py`. Stream generated speech when allowed. |
| Recorded audio and voice | `apple/Nex/Capture.swift`, `apple/Nex/Spool.swift`, `server/nex/worker.py` | Recover and queue audio segments on device. Upload by ID and record it durably. Transcribe, index, generate notes, and route recognized requests to the same conversation flow. |
| Pages | `apple/Nex/WorkspacePages.swift`, `server/nex/pages/` | Use private assistant turns or the native editor to prepare a draft. WebKit renders saved applications from their authorized snapshots. |
| Scheduled goals | `server/nex/workspace_jobs.py`, `server/nex/goal_runner.py`, `server/nex/goal_follow_up_jobs.py` | Read the persisted goal and schedule, ask the model which evidence it needs, run the authorized tools, and generate updates or check-ins for the workspace. |
| Private and device-local operations | `server/nex/privacy/`, `apple/Nex/PrivacyGate.swift`, `apple/Nex/ClockNotifications.swift` | Authenticate before accessing private results. Persist private questions and receipts separately. Apply device-local capabilities such as native alarms and screen permissions in the Apple app. |

The shared conversation code lives in `server/nex/conversation/`. `catalog.py` advertises tools and `plan.py` validates model proposals. Scoped Pydantic AI workflows use `local_agent.py` for native calls, tool results and bounded retries through the configured local model. `agent.py` handles follow-up tool selection. `reply.py` executes the plan and supplies the results to the reply writer. The account, browser, skills and other tool modules perform the operations. Nex keeps interactive approvals in `pending_actions` and binds scheduled decisions to the account, goal revision and occurrence. [Assistant contract](assistant-contract.md)

`server/nex/active_memory.py` stores account-owned structured facts and synchronizes them with `MEMORY.md`. Retrieval combines archive-wide FTS5 candidates and the account’s eligible vectors. With the multilingual model staged, `memory_encoder.py` embeds text on the CPU and `memory_search.py` ranks the results. `server/nex/models.py` manages archive inference and connects to the local model over Unix sockets, including streaming, configurable reasoning and optional routing to the paired Mac. [Archive setup](../server/README.md)

## Workspace Ideas

Mac and iPhone read the same account snapshot through the unlocked workspace. The first read queues
generation. A refresh keeps the previous cards available and joins any pending request. Opening Ideas
with a saved failure retries once. Polling then reports the job status without scheduling further work.

`workspace_ideas.py` supplies bounded Active Memory, enabled goals, saved stories, explicit feed interests
and up to three headlines from a feed edition generated in the past two days. Previous card titles help
Nex vary its next suggestions. `idea_generation.py` requests structured drafts and validates each card.
On refresh the server prefers cards with both a new title and a new prompt. A response that only repeats
previous cards shares the same single retry budget as a missing or unusable response. If the second
response contains only valid repeats, those remain usable. An explicit empty list is a successful result.
Failure preserves the previous snapshot. A feature change invalidates the pending job before it can
publish stale suggestions. Selecting a card opens an editable Chat or Goal draft without executing it.

## Private Pages

The iPhone tray and Mac sidebar share a paginated directory. The clients use the pinned workspace connection
for `/v1/workspace/pages` through the existing authenticated v2 transport. The API checks the account feature,
device role and workspace unlock. The editor, each approved application revision and each preview have separate lifetimes.
See the [Page API and examples](pages.md).

The archive creates additive tables in the account database. `pages/storage.py` separates saved and previous
definitions, drafts, snapshots and user state. Writes check the relevant revisions and request IDs.
The directory and active viewer use conditional versions. Private conversation receipts link to Pages independently
of inbox expiration. Deleting a Page removes its document, state, data, schedule and approvals. Content-free
request markers prevent delayed retries from recreating deleted work.

`pages/refresh.py` claims coalesced read jobs with expiring leases and uses the Goals recurrence calculator.
`sources.py` and `providers.py` query the existing local and connected readers. A revision or feature change
invalidates outstanding work. Only the native app can propose a declared operation for Sentinel review.
`pages/actions.py` binds approval to the initiating device, Page revision, tool contract and exact arguments.
It reserves dispatch before provider IO, then reuses the existing approved-write pipeline.

`PageWebPolicy.swift` and `PageWebSession.swift` construct the offline frame and control its lifetime.
Only the isolated content world can call the native handler. Swift validates bridge payloads and the active
workspace generation. The JavaScript interface exposes Page data and state, updates and action proposals.

## Storage and privacy

- The account registry stores salted scrypt password verifiers and hashes of random device credentials. Both client listeners resolve the credential before choosing an archive. Biometric challenges and workspace sessions are scoped to the authenticated device credential. Account settings require that workspace session. The archive owner can delegate member administration. The account registry rechecks roles and the acting device before each write. On encrypted hosts, the first owner registers over the pinned Apple connection or trusted browser TLS. The server checks the direct peer against local Tailscale identity and rechecks ownership inside the account transaction. The loopback console stays private. Legacy socket and one-use links remain available.
- The managed storage unit runs gocryptfs under the service user, separately from both application processes. Account creation, SQLite, recordings, indexes and settings all use the mounted view. The local server key permits unattended restarts. Losing that key can make a backup unreadable. A compromised host has access to mounted data.
- The host holds shared model settings and assets. The original owner archive stays at the root, and each additional account has a separate archive keyed by an opaque account ID. Each archive owns its SQLite databases, search index, transcripts, recordings, PDFs, integrations, context and scheduled jobs. The local model receives context selected inside that archive. Only the original owner can use the optional host-side Mac relay.
- Clients stage recordings in account-scoped queues until durable upload acknowledgement. Watch transfers carry the account scope through the iPhone relay. Review upload, recording, and sync behavior together when changing IDs or migrations.
- A self-service data reset revokes that account’s device sessions and records a pending reset in the account registry. The archive and live voice services restart to release their shared archive lock. The archive service takes the exclusive lock, erases the requesting account’s workspace, and rotates the local queue scope before accepting another sign-in. The account registry keeps the login and role.
- The admin console is bound to server loopback. The archive’s private permissions and backup process apply to both the database and the audio store.
- Speech, screen capture, location sharing, account access, and notifications have independent permissions. Detailed Mac screen observations stay on the Mac. Enabled integrations can transmit their permitted request data to external providers.
- Account-wide Private Chat rules apply to new typed messages. Automatic uses the chat destination, image attachments, successful history recall and the planned tools. If no other rule requires the private inbox, Nex checks the text against any selected topics. An uncertain match stays private. A missing or invalid model decision stops the turn before any tool runs or shared history is saved. The model can miss a topic, so users can still choose Private for one message.
- Chat history skips optional rules for one message. Required protections still apply, including for generated images, account tools and quoted private answers. Public turns exclude inbox-only tools from later planning steps. A pending request keeps its original storage decision across retries. Private exchanges stay outside shared history and its search index. Private web lookups keep citations with the answer and send the permitted query to the web provider.

MCP connections and discovered tool schemas live in the account's archive database. The shared assistant
planner offers tools allowed by the account’s per-tool permissions. The server checks those permissions
and current MCP tool metadata before dispatching calls from an unlocked workspace or approved voice
request. Scheduled runs have a connection-level opt-in for reads and a tool-level opt-in for writes.
Nex verifies that the request authorizes a write. For scheduled writes it saves the run’s plan and
reserves each action before dispatch, then records the tool outcome to prevent replay after interruption.
The Nex host supplies configured credentials directly to the endpoint.

Built-in Gmail, Google Calendar, and TickTick writes use the same planner, private execution path, and scheduled-run
receipts. Their credentials store the provider scopes and workspace write settings together. Adding a write scope
requires OAuth consent. The execution path rechecks the account's write setting immediately before calling its API.

## Main chat and side chats

The iPhone tray and Mac sidebar use the same account directory. Each typed turn, history page and follow-up belongs to one chat. Existing history, older clients, voice turns and scheduled goal updates use Main chat. The optional `chat_id` in a paged workspace snapshot also requests the directory. Its revision lets devices detect a removed chat or discard stale pages after a clear. Only clients that request `threads=1` receive side chats in the unlocked private inbox.

The workspace chat controls remove conversation text from history, search, replay results and the private inbox. The server keeps retired exchange IDs to reject retries. Main chat remains available after a clear. Previously displayed goal updates and recorded voice cards leave the timeline while their original goals, files, alarms, recordings and transcripts remain in the workspace. New updates still appear.

If an approved shared question fails, its user row carries an optional `failure_code` in both history formats.
The status changes the sync cursor without creating a reply, citation, learning event or spoken message.
A missing answer older than five minutes is shown as interrupted if the writer left no status. Retrying a
pending typed turn reuses its saved plan. Completed replies supersede failures even across page boundaries.

Accepted questions that fail before a disclosure decision stay in the protected inbox as failed items.
Updated clients request `failures=1` on the unlocked inbox to receive these `routing_failed` items. Older
clients would permanently hide a later shared answer with the same ID. A retry of an unexecuted typed
question requires the original sender, chat, text and options. A failed private operation that reached
execution keeps its receipt and cannot be dispatched again by resending the same ID.

## Source boundaries

The server ships its Python package, tests and deployment examples. The Apple source ships a single Xcode project for three apps with shared Swift sources, plus a local Swift package with upstream dependencies. They interoperate over documented-in-code HTTP and live protocols. Keep wire compatibility and coordinate releases when those interfaces change. Build each component in isolation to verify a new dependency has landed in the right archive.

## Chat activity and private media

The unlocked Mac and iPhone clients reuse the Studio picture route for draft generation, approval, style selection, history, restoration and deletion. The explicit creator mode selects the local renderer. Nex designs animated characters with a constrained schema, and the native drawing code renders their poses. An image draft uses one offline diffusion render. Unapproved drafts are transient. Each account retains its current JPEG, one optional character and a shared mode. Older clients can still read or upload the JPEG. A write transaction archives displaced content and advances a revision. Updated clients submit their last revision to detect stale writes. The existing private inbox refresh sends a snapshot only when that revision differs. History pages carry small thumbnails or character traits, and restoring a portrait uses its full stored JPEG.

The unlocked inbox reports the sender’s Private Chat choice (`private_message`) separately from access requirements. The optional `privacy_rule` records one matching rule or an explicit choice for the badge explanation inside the unlocked inbox. The badge is presentation only. All inbox rows retain the same protection for reading, copying, replying, playback and retention. The selected image tool sets `image_request` so the active thread can show progress while its request is working. Only `has_image` indicates that the PNG is ready for download. A portrait edit uploads a square crop and leaves the original PNG intact.

The shared capability router offers `create_image` as a private tool. The archive stores the resulting PNG in the private request transaction domain. Dismissing a private request removes its image. Clearing Main chat or deleting a side chat preserves the PNG by request ID until normal private retention expires, without retaining the prompt or answer. The image and portrait endpoints require the active workspace and keep binary data out of the timeline and model prompts. The memory import preview extracts facts without tools. Clients that send a document revision also get a model comparison against a bounded set of complete About you bullets. The server validates matched IDs and returns the original and proposed text for review. The app applies only selected changes to that revision. A context save refreshes the searchable facts and removes superseded document entries. Older clients retain the additions-only preview.

The archive process publishes transient tool activity through a conditional wait on `/v1/workspace/studio/activity`. Frames and gestures never enter history. The server resolves the workspace and controlling device from authentication, checks the current browser ID and grants a renewable input lease to one device. Interactive page contents return to the model as untrusted browser evidence. Ordinary search uses concurrent text reads and reports actual progress independently of the browser. The managed model bridge prefers Excalibur for completions, streams and embeddings. Only the owner can use the optional Mac relay on failure, and a stream that already emitted a delta cannot restart on a different model.

## Interactive public browsing

Typed Chat can open an explicit page or select a numbered public search result. The model chooses
the next action in `conversation/browser_actions.py`. The source for a visit comes from the authorized
search results, and the action refers to a control on the current page. Keep the Playwright session
in the archive process so streaming and takeover share the same activity. The browser gets at most
six actions in 90 seconds. Control renews every five seconds while the unlocked panel is active.
The 12-second lease expires after contact is lost. A takeover invalidates an in-flight model decision.

The isolated Chromium has no direct network access. `studio/browser_transport.py` mediates bounded,
cookie-free public HTTPS GETs, including public static assets and same-origin JSON reads. Keep
the ordinary text reader's stricter URL policy independent. The browser exposes individual DOM
links, structured public lists and, on supported stay pages, dated listing cards. The provider
adapter reads only public page data, checks the returned date filters and excludes alternate stays.
The model decides when to use those capabilities. `conversation/browser_evidence.py` preserves
the link and details of each result together and sends them through normal web citation review.
