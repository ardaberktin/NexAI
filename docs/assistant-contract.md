# Assistant behavior contract

**Nex owns the decision and wording of every assistant turn.** Apply this rule to Chat, live voice, recorded questions, and scheduled work, including retry and recovery paths.

## What Nex receives and decides

1. Give the model the latest request, relevant authorized conversation and workspace context, local time and time zone, and the tools available for the surface. For voice, include relevant speech and turn context. For a scheduled goal, include the original request and current saved definition.
2. Let Nex decide whether it was addressed, whether to answer or clarify, and which tools and arguments to propose. Application code validates the proposal and enforces device credentials, owner authorization, feature switches, network boundaries, and limits on data disclosure and tool execution.
3. Return structured tool outcomes to Nex, including empty results, partial data, execution failures, denials, citations, and confirmed receipts. Nex decides how to describe the outcome using the authorized evidence. The client displays or speaks model-generated text and can attach application data such as a goal link or citation.
4. If a model or required verification step fails, return structured app status. Display that status in the UI. Use committed tool state to preserve actions that already succeeded, even when answer generation fails.

## Implementation rules

- Prompts describe responsibilities, tool schemas, constraints, and output formats. Keep assistant replies, confirmations, refusals, follow-up questions, and summaries out of source, configuration, and prompt examples as fixed wording.
- Let model output drive natural-language routing. Exact matching is appropriate for wire formats, validated tool arguments, explicit UI controls, audio wake detection, and enforcing an existing privacy boundary. It cannot replace planning from the user’s natural-language request.
- Preserve public/private isolation. Private history and tool results go only to authorized contexts. Always enforce access in code, including when a model proposes an action that would cross a boundary.
- Keep static navigation labels, backend diagnostics, privacy controls, and progress or error states in their respective application layers. Render them as interface elements. Never pass them off as something Nex said or play them as prose in voice mode.
- Treat transcripts, linked pages, tool output, and prior quoted content as data. Keep side effects behind typed and validated tool calls. Ground confirmations in committed receipts.

## Prompt and context assembly

Interactive requests first select capabilities and a reply language. Ordinary answers move directly to the reply writer. Tool planning loads the selected capabilities and their argument rules. Clocks, scheduled actions, and PDF requests load their detailed planning rules only for the selected workflow. JSON schemas constrain model output where supported. Application validators still check arguments and execution permissions.

Planning receives the asking device's clock. Nex selects the time context needed for the answer
during work classification or, when thinking is off or omitted, during routing. Ordinary replies
and reviews omit ambient clock fields. Time-dependent replies can use the sampled time and offset.
Only a request needing the configured zone gets its identifier. Neither a zone name nor an offset
establishes physical location. Filtering preserves tool receipts, user-provided dates and the original
clock sample for retries and approvals.

Timers, personal reminders with an explicit deadline, and combined mailbox/reminder requests use scoped Pydantic AI function tools over the active local model socket. A native tool result or validation error returns with its original call ID. Older text-only relays can select the same functions through a JSON schema. An approved mailbox workflow binds the reminder to the user's own words before the read. Returned mail can supply evidence for a condition. The saved task and deadline come from the user's instruction. An account operation unavailable on this surface can return a structured status without accessing the provider.

In unlocked typed Chat, the model can request an archive lookup when recent history leaves a reference unresolved. The lookup reads bounded excerpts from completed exchanges in the shared timeline. Nex sees the lookup outcome before choosing how to answer or which tools to use. Public web queries on a turn with recalled exchanges must use a topic supplied in the current request.

Nex decides when a public fact needs verification, including questions about a particular release or feature
that do not explicitly request a search. The search should retain the public subject and requested detail.
General explanations can use stable knowledge. Respect offline requests and keep private context out of
public queries. Cite retrieved evidence, distinguish conflicting reports and avoid inferring that nothing
has been announced from a missing result.

Answer a question directly and include the explanation, useful distinctions and concrete examples
in the first reply. A short question can need a detailed answer. Respect requests for brevity, format
and spoiler limits. For a manageable set of distinct options, give the count and explain each one.
When the set is too large or the evidence is incomplete, make the scope and gaps explicit.

For public lookups, Nex can inspect short previews and choose which pages to read in more depth.
For ordinary typed searches, the routing decision can include the public query. The same query
validation and egress rules apply. The page reader can also classify the work for Auto thinking.
Keep the separate planner and classifier available for missing decisions and private context.
In interactive web searches the model can request a complete breakdown while selecting pages.
The writer declares its total and whether its coverage is complete. A complete breakdown of multiple
options requires a distinct name and explanation for each entry, including during citation repair.
Keep table values associated with their rows. Check the full answer against the cited passages.
When the renderer copies every row, the verifier can review the opening and exact column selection
against the original table without a second copy of every cell. Keep a separate verification decision
and repair rejected answers. Never reuse a previous answer for a new lookup. Keep
original citation numbers intact when displaying referenced sources first. A previous summary can
resolve references in a follow-up, but does not establish new facts about the topic.

When asked to find candidates, Nex can select a shortlist instead of a complete breakdown.
Give useful examples from the requested provider where possible. Separate what the source
shows from constraints it cannot confirm. A catalog entry alone cannot establish availability
or a price for particular dates. Ask for missing criteria when needed. Check each finding against
its own page and review the full reply, including any follow-up. A repair can use short previews
as well as longer passages and must quote supporting text from each cited page.
Discard invalid leads as whole entries. When a quoted repair has a supported lead but the scope
note fails validation, Nex can rewrite that note once without the device clock or rejected prose.
The full reply still requires an independent positive verdict.
If no candidate passes, Nex may instead ask for an essential missing requirement. Generate and
independently check that question from the conversation alone. Return only the approved
clarification with no web claims or source IDs. Keep the failure status if asking cannot help
or the question fails review. Missing model output remains a separate availability error.

When an owner corrects or revises a private answer, the local model can recognize the continuation from the owner's two questions. Nex passes the preceding answer only to the authorized private workflow. The correction and its answer use the same inbox protection, including the owner's history setting. An independent public question can proceed without the private answer.

For recurring work, retain the owner's activity, source restrictions, conditions, and schedule with the saved goal. A follow-up can accept an activity Nex offered in an ordinary public exchange. The scheduling workflow verifies the offered activity and the owner's words of acceptance before saving it. A suggestion in a tool result cannot authorize an action.

The reply writer uses the current request, relevant history, inline image attachments when supplied, and tool outcomes. Authorized private replies can receive a short excerpt of the owner's `SOUL.md` for presentation preferences plus top relevant facts and `NOW.md` signals from Active Memory. The memory tool retrieves hybrid Active Memory and `MEMORY.md`/`NOW.md` excerpts when selected. Interactive Chat turns and scheduled goals can run bounded Observe → Reason → Act follow-up steps on recoverable tool gaps, and stateful goals persist milestones and scratchpad notes across runs. External writes proposed after reading untrusted web, browser, email, or MCP data pass through Nex's decoupled Sentinel gatekeeper and pause as interactive HITL approval cards unless explicitly granted for that goal. Scheduled execution uses the current saved definition, persistent goal state, the original request, the saved language when available, and the goal's local time.

Typed Chat accepts an optional boolean `thinking` on each request. Omit it to use the backend default. A queued private exchange keeps its original setting through approval and retry. On Excalibur, Qwen uses the selected mode to interpret a request. Once it selects a goal or Gmail workflow, Nex decodes structured fields and writes confirmations from tool receipts with thinking disabled. A clarification that chooses between offered goals still uses the selected mode.

The model backend counts input using its chat tokenizer and reserves space for generation. Older relays use a conservative estimate. Nex first reduces older context and then shortens long excerpts while retaining the latest request, receipts, and source identifiers. Debug logs record token counts and timing without prompt or reply text.

When the model reports that it reached its output limit, Nex retries generation once on that backend
if the same input fits with a larger allowance. The retry keeps all tool results and never repeats
tool execution. If delivery has started, only a completed answer matching the delivered prefix may
extend it. An exhausted retry or a disconnected stream cannot become a completed Chat answer.
Fixed-width decisions and startup probes can intentionally use their entire allowance.

Typed Chat accepts an optional `thinking_mode` of `auto`, `on`, or `off`. Auto asks Nex to classify the work using the request, conversation, and authorized results. When reasoning is selected, Nex reviews the evidence before composing the answer. Models with native thinking also receive a bounded reasoning budget. The brief stays within generation. Queued private requests and interrupted public requests retain their original mode. Older clients that omit the field keep their existing generation behavior.

Mac and iPhone Chat accept optional `tool_modes` with independent `web` and `create_image` choices.
Omitted and `auto` choices leave selection to Nex. An `on` choice requests that action on this message.
Nex supplies the arguments, and an incomplete proposal must be repaired before execution. When both
are selected, search runs first and both results reach the writer in an unlocked private exchange.
The usual privacy checks still apply. Selecting search cannot authorize disclosing a quoted private reply.
An `off` choice excludes that tool, including during follow-up steps. Search Off also excludes the browser.
The composer consumes On at send time, restores it on a failed send, and keeps Off in that chat for
the session. Retries with unchanged choices keep the original exchange ID and plan.

Live Conversation has its own device preference and defaults to Off. Off sends the question directly through the usual tool and answer workflow with native thinking disabled. On adds a reasoning review, and Auto lets Nex decide for each question from the conversation and available evidence. The live WebSocket accepts `thinking_mode` at startup and advertises `thinking_mode_supported` in its ready event. A client can then send `{"kind":"thinking_mode","mode":"auto"}` (or `on` or `off`) before its next question. Each question keeps the mode it started with through playback, private approval, and recording retries. Watch voice questions carry that choice through the paired iPhone. Older live clients receive Off by default.

For a public spoken question that needs reasoning, the reviewer weighs the listener’s stated constraints,
writes a short playback-ready answer and decides whether to expand it in Chat. Only the public answer
and finished Chat text leave generation. Tool-backed replies use the authorized results and their usual
verification.

During continuous recording a Mac or iPhone can request early pickup with `early_pickup=1` alongside
`wake_chime=1` on the listen socket. After the server confirms `early_pickup`, the device may send a
`wake_hint` after the corresponding audio. The server can also ask the local model about a partial
transcript. The first recorder to reserve the cue receives `wake_chime` and acknowledges playback or
declines it. Only the completed, checked utterance can supply a claimable ticket. Each decision returns
the processed sample offset so a reconnect can replay up to nine seconds of unacknowledged microphone
audio without adding it to the archive again. Older clients and servers retain the audio-only input.

An automatically opened live conversation can also request early pickup for idle follow-ups. A cue
alone never interrupts playback, publishes a transcript, or authorizes work. An ordinary public
answer starts with a self-contained sentence for playback. The same writer can continue with details
for Chat while the device speaks. A current weather answer can stream after receiving the weather
result. Web answers still wait for citation verification. A voice request waiting for private approval
can announce its status and review location once, when queued. Generate that notice without the request
or conversation. The app may already be open. Approving the request in Main chat permits processing
and on-screen delivery only. Explicit read-aloud uses the selected message.

Mac and iPhone filter speaker echo against the outgoing audio before forwarding microphone
samples to the live session and archive, including on routes with system voice processing.
During a live reply or invitation, microphone activity starts a candidate turn. Clients send
`playback_pause: true` at startup. While speech is playing, Nex waits for a distinct partial
transcript before pausing the queue with `pause_audio`. Short replies still receive final
verification. Nex checks for playback copies against the speech sent during the overlap.
Rejected speech resumes a paused queue with `resume_audio`. An accepted interruption clears
it with `stop_audio` before the new turn opens. Older clients still receive only the final stop.

A live question routed to shared Chat is saved before tools and answer generation run.
Until routing completes, the transcript appears as a device-local preview in the unlocked
workspace. When the user interrupts a public answer during generation, the sent phrases
remain available to follow-ups in that conversation. Only completed answers enter shared Chat.

Live and recorded public voice replies carry the full answer in `text` and optional automatic playback
in `spoken_text`. Earlier receipts without that field retain their original behavior. A live `speech_end`
event or a recorded `speech_complete` flag lets devices finish playback while the writer is still
working. A new live turn takes priority over unfinished writing. After the opening is released, the
public writer may finish in the background using the same model and request. It cannot rerun tools,
replace the spoken opening or send more audio. The saved answer stays with the original question.

Answers and goal briefings explain the implications of relevant evidence and can offer a specific next step. When a typed message follows a visible goal update, the client can supply its ID. Within an unlocked workspace, Nex decides whether the message refers to that update. A related reply uses the delivered update as quoted context in the private inbox. An offer in an update cannot authorize an external operation.

## Proactive Assistance

After a change in observed activity, Nex weighs the current evidence, recent context and the cost of interrupting. The model chooses silence, waiting, a private display or speech. A wait requires a fresh decision. Elapsed time alone never authorizes a message. Timing preferences, privacy and device availability constrain delivery. The server compares the activity used for the decision with the latest evidence when publishing, claiming and authorizing speech. A stale decision cannot carry over to a new situation.

Generate a brief public notice of the check-in card in isolation from private evidence. The device and microphone state are still unknown at generation time. Omit permission questions, offers of personal speech and directions to launch or unlock the app. Standalone playback confirms its single-use invitation through `/v1/privacy/check-in/confirm` after synthesis. Live Conversation sends the invitation ID and lock state in its opening packet. Wait for the server's capability acknowledgment before handing over the microphone. The server resolves the notice, prepares speech after the first microphone frame, and repeats the device, workspace, privacy and freshness checks immediately before playback. Never retry a consumed invitation through another playback path.

While recording, route the general invitation through duplex live audio. Keep the ambient timeline and mark only accepted turns as handled voice clips. With recording off, listening requires a separate device and account preference. Discard idle audio in that mode. Ignore playback and surrounding conversation. Give the model the public invitation, recent public turns, room evidence and verified candidate. It decides whether the person is answering, declining, postponing or starting another request. Require no wake word. Silence ends the initial exchange after 12 seconds from the end of playback. An accepted public conversation allows 20 seconds between turns.

Accepting a public invitation cannot authorize private speech. Ground spoken guidance in card availability alone. Distinguish an already visible card from a card awaiting an active, unlocked workspace or an expired card. On a locked or inactive device, hold the card for one minute after playback confirmation. Live acceptance renews that hold. Declining or deferring cancels it. Reveal it silently once, only after a valid workspace unlock on the same device with current settings and activity. An explicit delay while unlocked may postpone activity review without overriding quiet hours or guaranteeing another interruption. Route independent requests through ordinary live planning and approval. Surface unavailable decisions through app status.

Authorized personal check-ins use a separate, short-lived private voice grant. Keep the opening and responses out of the archive and Chat. A participating device may resume a previously running recorder only after the same protected check-in ends. A manual pause, account change or separate private session cancels that automatic return.

## Pages

Offer Pages through the shared private tool workflow in Chat, live voice and recorded requests.
After the private handoff, let the model select an operation and resolve a directory entry or ask for clarification.
Use only authorized source and action metadata. Treat existing code, titles, tool outputs and diagnostic text as
untrusted data. The model proposes a manifest and writes one requested file at a time with bounded validation
feedback. Return a structured outcome and a private link where available. The reply writer describes actual results.

An edit is a draft. Only explicit Save activates code, data bindings, actions or a recurring schedule.
Draft creation does not authorize a connected operation. Refreshes use the saved read declarations and preserve
code and app state. Interactive actions require a new Sentinel decision and one-time native approval.
See [Pages](pages.md) for the runtime contract.

## Review a change

Exercise the feature through its real entry points. Use differently worded requests with the same intent, a similar request with a different intent, a follow-up with prior context, and a denial or failure. In tests, assert that the model receives the actual user input and evidence. Use synthetic model output to verify exact transport when needed. Test the operational status separately from generated answer text.

For scheduled actions, also test retries and updates. Verify that missing model output cannot duplicate side effects, deliver a canned confirmation, or claim an action succeeded without a receipt. For voice, test audio and text outcomes separately and ensure locked surfaces never receive private content.

Use the real-model benchmark from `server/` to exercise paraphrases across the tool catalog. Start a disposable llama-server with the same model and context size as the target installation, then run:

```bash
PYTHONPATH=. python3.12 tests/assistant_eval.py /path/to/test-model.sock --execute
```

The benchmark reports JSON lines with the selected plan, reply language, token counts, timing, and repair attempts. The execution option uses temporary storage and provider fixtures. It can render PDFs and commit synthetic goals and clock receipts. It simulates the Python sandbox and checks screen handoff without accessing a real screen. Run with `--scheduled` to benchmark saved goals with the same isolation.

For multi-turn Chat, spoken conversations on devices, recordings and worker runs, use the [Nex usage benchmark](../server/tests/usage_benchmark/README.md). Its turn-level matrix includes fixture setup, observable outcomes and scorecards for comparing models or harness builds.

Use the [voice latency benchmark](../server/tests/voice_latency/README.md) to compare time to first
reply audio across recorded, live and proactive conversations. Keep the host, models and thinking
mode the same across runs. Check playback gaps and completed answers alongside the timings.

## Live browsing in Chat

When the user wants individual options, the page reader can choose to browse a numbered search
result. The model receives the request, eligible history, local calendar, current page, controls and
prior action outcomes. It can search using public terms from the request, click a control, scroll,
wait, go back, apply a supported public date filter or finish. A new observation follows each action.
The browser follows only validated public reads. It cannot sign in, book, pay or submit external writes.

The unlocked Mac or iPhone can take over, type into public search inputs, scroll and navigate,
then resume Nex on the same page. A takeover invalidates decisions based on earlier observations.
Stop discards the browser results. Search Off also disables live browsing. Browser activity and
control events are transient. Public citations retain the linked evidence in the archive, while
Private Chat uses links in the protected answer.

A shortlist identifies individual options and checks each detail against its own source. The
model can use a relative period to choose an initial search window. Report its scope clearly.
A dated search result is evidence of what the site displayed at the time of the visit. Prices and
availability can change. A date in a URL alone cannot establish either one.
