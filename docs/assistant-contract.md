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

In unlocked typed Chat, the model can request an archive lookup when recent history leaves a reference unresolved. The lookup reads bounded excerpts from completed exchanges in the shared timeline. Nex sees the lookup outcome before choosing how to answer or which tools to use. Public web queries on a turn with recalled exchanges must use a topic supplied in the current request.

The reply writer uses the current request, relevant history, and tool outcomes. Authorized private replies can receive a short excerpt of the owner's `SOUL.md` for presentation preferences. The memory tool retrieves relevant `MEMORY.md` and `NOW.md` excerpts when selected. Scheduled execution uses the current saved definition, the original request, the saved language when available, and the goal's local time.

The model backend counts input using its chat tokenizer and reserves space for generation. Older relays use a conservative estimate. Nex first reduces older context and then shortens long excerpts while retaining the latest request, receipts, and source identifiers. Debug logs record token counts and timing without prompt or reply text.

Typed Chat accepts an optional `thinking_mode` of `auto`, `on`, or `off`. Auto asks Nex to classify the work using the request, conversation, and authorized results. When reasoning is selected, Nex reviews the evidence before composing the answer. Models with native thinking also receive a bounded reasoning budget. The brief stays within generation. Queued private requests and interrupted public requests retain their original mode. Older clients that omit the field keep their existing generation behavior.

Answers and goal briefings explain the implications of relevant evidence and can offer a specific next step. When a typed message follows a visible goal update, the client can supply its ID. Within an unlocked workspace, Nex decides whether the message refers to that update. A related reply uses the delivered update as quoted context in the private inbox. An offer in an update cannot authorize an external operation.

## Review a change

Exercise the feature through its real entry points. Use differently worded requests with the same intent, a similar request with a different intent, a follow-up with prior context, and a denial or failure. In tests, assert that the model receives the actual user input and evidence. Use synthetic model output to verify exact transport when needed. Test the operational status separately from generated answer text.

For scheduled actions, also test retries and updates. Verify that missing model output cannot duplicate side effects, deliver a canned confirmation, or claim an action succeeded without a receipt. For voice, test audio and text outcomes separately and ensure locked surfaces never receive private content.

Use the real-model benchmark from `server/` to exercise paraphrases across the tool catalog. Start a disposable llama-server with the same model and context size as the target installation, then run:

```bash
PYTHONPATH=. python3.12 tests/assistant_eval.py /path/to/test-model.sock --execute
```

The benchmark reports JSON lines with the selected plan, reply language, token counts, timing, and repair attempts. The execution option uses temporary storage and provider fixtures. It can render PDFs and commit synthetic goals and clock receipts. It simulates the Python sandbox and checks screen handoff without accessing a real screen. Run with `--scheduled` to benchmark saved goals with the same isolation.
