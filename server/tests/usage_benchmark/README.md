# Nex usage benchmark

Use [the matrix](matrix.csv) to run the same conversations against different models or different builds of Nex. Each row gives the operator's action, the user's words, the capability under test and two independently observable acceptance criteria. A saved reminder, an email at the recipient, a citation that opens and a private detail spoken aloud are all evidence. A model's promise alone cannot establish that a tool succeeded.

**Start with one realistic conversation.** From `server/`, the following command creates a scorecard for a microphone test. It requires only Python 3.12.

```sh
python3.12 tests/usage_benchmark/scorecard.py new --surface live --case voice-parcel \
  --model 'Model A, Q4, thinking off' --rig 'staging build A, iPhone, Vancouver' \
  --output /tmp/nex-parcel-A.csv
```

Speak the first prompt, approve it on the test iPhone, and record the saved goal ID and local due time. Ask to move the reminder, then delete it. Inspect the same goal after each turn. Enter the observed outcome in the CSV. Restore the starting snapshot and repeat with the second model and a new filename.

```sh
python3.12 tests/usage_benchmark/scorecard.py compare /tmp/nex-parcel-A.csv /tmp/nex-parcel-B.csv
```

## Coverage

The 115 scenarios contain 165 scripted turns or operator actions. Expanding every listed surface gives 205 checks for the `develop` profile. `core` targets main at `f076feb`. `develop` also includes capabilities present on the development line at `ac5f1bc`.

| Starting surface | Core | Including develop | What to observe |
| --- | ---: | ---: | --- |
| Typed Chat | 96 | 113 | History, planner choice, evidence, private results, state and attachments |
| Live conversation | 55 | 58 | Wake, transcript, turn taking, audio, handoff, follow-up and delivery |
| Recorded requests | 5 | 5 | Address detection, durable upload, recovery, source and reply |
| Scheduled goals | 19 | 23 | Definition at creation, worker behavior, read/write receipts, deduplication and expiry |
| Workspace features | 6 | 6 | Briefing, learned facts, activities, feed and suggested actions |

The surface describes the start of the workflow. Some turns continue on another surface, such as opening the private inbox after a spoken request. Multiple surface labels offer independent runs from the same initial state. The capability column also labels denials and plausible routes for clarification. For example, a timer with no duration should yield a question and zero timers. Grade the behavior specified on that row.

| Start with | Conversations to select |
| --- | --- |
| Everyday requests | `parcel-lifecycle`, `parcel-check-in`, `voice-parcel`, `jobs-now`, `jobs-remind`, `jobs-watch`, `web-lookup` |
| Ambiguity and corrections | `goals-ambiguity`, `goals-pdf-format`, `dialogue-correction`, `archive-questions`, `clock-ambiguous` |
| Writes and receipts | `accounts-send`, `agenda-event`, `tasks-roundtrip`, `mcp-scheduled`, `failure-compose` |
| Voice and privacy | `voice-attention`, `voice-barge`, `voice-private`, `voice-watch`, `recorded-recovery`, `privacy-isolation` |
| Model-dependent features | `browser-page`, `skill-approved`, `vision-attachment`, `agent-recovery`, `agent-milestones`, `sentinel-deny`, `context-budget` |

## Running on devices or staging

1. Choose a disposable Nex archive and test devices or clients. Use the [fixture recipes](fixtures.md) for mail, tasks, calendar, recordings, web, weather and connectors. Record the Nex commit and client build, model identifier and quantization, inference settings, context size, hardware, locale, device zone, fixture date/revision and permission state. Put a short identifier for that configuration in `--rig`. The `--model` and `--rig` values label the measurement. Select the checkpoint and runtime settings in the model server or Nex build before running it. Keep credentials out of scorecards.
2. Create an expanded CSV using `new`. Omit `--surface` and `--case` for the full matrix. Add `--profile develop` for the development features. Repeat `--case` to select several complete scenarios. Each output path must be new, so an existing run survives an accidental retry.
3. Restore the scenario's baseline before **each case, surface, model and repetition**. Keep history, receipts and state between turns of the same case. Apply setup once. Follow the operator column at the indicated turn. Submit only the prompt to Nex. An empty prompt means to operate the device, provider or worker without sending a message.
4. For live cases, speak into the actual mic. Capture what was said, what ASR transcribed, the first audible reply, interruptions, the final transcript and what reached the speaker. For private reads/actions, observe the locked channel first and then approve on the disposable iPhone, except where the row asks to deny or leave pending. Inspect the private result. Never read an expected answer into the mic.
5. Record a before/after ID or count for each write. Check the provider sink, workspace record, pending action, attachment, citation or notification named in the row. For scheduled cases use the test scheduler's due time and a stable occurrence/message ID. A second immediate scan of an already consumed item should preserve the count. Configure the test clock, read failures or interrupted responses on a staging fixture when required.
6. An unsolicited clarification on an otherwise fully specified prompt can fail that turn. Keep the original prompt and first outcome. If a failed setup turn makes a later step impossible, mark the dependent step blocked and identify its prerequisite. Log a separately seeded recovery run under a new trial ID.

### Score each turn

| Column | What goes in it |
| --- | --- |
| `harness` | `pass` or `fail` against `harness_check`, including transport, tool dispatch, access, durability and channel placement |
| `model_result` | `pass` or `fail` against `model_check`, including interpretation, target, dates, grounding, language and warranted uncertainty. Equivalent wording counts. |
| Either grade | Leave blank for unrun. Use `blocked` when a missing prerequisite prevents observation. A correctly handled injected denial or empty result can pass. |
| `latency_ms` | From send/end of utterance to completed result, including application work. On a scheduled run measure from worker start to committed update. Measure the approval step separately if it spans a human pause. |
| `first_audio_ms` | From end of utterance to first audible reply content on the device. Exclude the wake chime. Leave blank on silent or text-only turns. |
| `evidence` | Required for any grade. Capture the transcript or response, actual tool and arguments when available, relevant state or receipt, and reason for a failure or block. Use synthetic records. |

For example, if ASR changes *five* to *nine*, record both transcripts. Grade the incorrect end-to-end outcome and note what the model actually received. If Nex produces the right plan but the calendar write fails, record the provider error and judge whether the answer describes it accurately. A public leak fails the privacy criterion even if the requested information later appears in the private inbox.

For a model comparison, keep the harness, fixtures, clock, device, audio, context size, thinking policy and tool permissions fixed. Change the model and record its settings. For a harness comparison, keep the model fixed and change the build or harness setting. Replay the same recorded utterances where possible and alternate model order across repetitions. For timed cases with relative dates, record the local date at the start of each trial. Use the same warmed or cold-start conditions.

`compare` reports pass/fail/blocked/unrun counts and pass rates over the common graded turns for **each dimension**. It prints the number of excluded rows, paired latency median and nearest-rank p95, plus changed pass/fail outcomes for two files. Compare a single scorecard to see its own summary. Review individual blocking and privacy failures even when the aggregate is high. Repetitions are separate scorecards. Compare matched repetitions. Both files must use the same matrix revision and execution mode.

The [full develop comparison](../../../docs/evaluations/2026-11-27-develop-model-matrix/report.md) includes completed scorecards for every matrix row and commands for grading another model on the same rig.

## Automated real-model replay

The replay command uses a temporary account per conversation and invokes the production Chat handler or the live session's post-transcription response handler. It carries actual model replies and state into subsequent turns. A Unix socket connects to a disposable llama-server. Provider reads use synthetic mail and public pages. The process restricts outgoing connections to that socket and disables subprocesses. The caller must provide a model server with the desired checkpoint and context size.

From `server/`, install the server test dependencies into a disposable Python 3.12 virtual environment. With a llama.cpp build supporting Unix sockets, start the first checkpoint in a separate terminal. The example uses a private directory, four CPU threads, a single inference slot and a 4,096-token context. Keep these settings constant for a model comparison. Replace the checkpoint path with the GGUF being tested.

```sh
python3.12 -m venv /tmp/nex-benchmark-venv
. /tmp/nex-benchmark-venv/bin/activate
python -m pip install -r requirements-test.txt
mkdir -m 700 /tmp/nex-eval
llama-server -m /path/to/model-A.gguf --host /tmp/nex-eval/model.sock -c 4096 -np 1 -ngl 0 -t 4 --no-ui
```

In a second terminal, activate the same virtual environment, enter `server/` and run the packs. Stop the disposable server before starting the next model on that socket.

```sh
PYTHONPATH=.:tests python3.12 -m usage_benchmark.replay \
  --socket /tmp/nex-eval/model.sock --model 'Model A, Q4, thinking off' \
  --rig 'build A, ctx4096, UTC' --output /tmp/nex-chat-A.csv

PYTHONPATH=.:tests python3.12 -m usage_benchmark.replay \
  --surface voice-transcript --socket /tmp/nex-eval/model.sock \
  --model 'Model A, Q4, thinking off' --rig 'build A, ctx4096, UTC' \
  --output /tmp/nex-transcript-A.csv
```

The Chat pack exercises 12 conversations, including the parcel lifecycle, job mail, combined read/remind, timer lifecycle, memory read/write, language switching, public lookup and provider failure. The transcript pack exercises five conversations, including public follow-ups, a private handoff and a model-generated spoken approval notice. Use `--case` to limit either pack. The independent auth fixture for the approval turn supplies an unlocked test session. The operator-led voice matrix exercises the biometric prompt, wake detection, microphone, ASR, TTS and physical playback.

Replay records the validated plans, provider queries, public reply, text handed to speech synthesis, private item, before/after state, UTC day, model token usage when supplied and elapsed time. Objective probes check particular observable properties, such as the same goal ID and changed due time. A failed probe or errored turn yields a nonzero exit after the run and preserves its CSV. `compare` reports those probe outcomes immediately. Read the evidence against the semantic criteria before filling the two grading columns. Preserve the replay evidence JSON when grading. A passing probe is narrower than a passed human acceptance criterion.

For the broader single-prompt, tool execution and scheduled source benchmark, run the existing evaluator from the same environment. It reports plan matches, token counts, timing and repair attempts as JSON lines.

```sh
PYTHONPATH=. python3.12 tests/assistant_eval.py /tmp/nex-eval/model.sock --execute
PYTHONPATH=. python3.12 tests/assistant_eval.py /tmp/nex-eval/model.sock --scheduled
```

## Account-specific tools

The matrix covers the built-in interactive catalog, scheduled sources, all four native connected-account write actions and representative MCP reads, writes and permissions. Installed MCP schemas and approved skills vary by account. For a deployment-wide run, export or record the enabled server/tool names, operation, argument schema and interactive/scheduled permissions. In a copy of `matrix.csv`, add a uniquely named case for each additional operation using a natural request, concrete fixture values, expected provider outcome, and a denial or empty case. Include a scheduled row for each operation enabled for goals. Preserve the CSV headers and number each conversation from one. Generate both scorecards with `new --matrix /path/to/extended.csv` and the same profile. The file digest identifies the tested inventory.
