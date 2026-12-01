# Trial method

The reference suite is [the develop matrix](../../../server/tests/usage_benchmark/matrix.csv). Each row in the comparison identifies one conversation, surface and turn. A model receives the prompt, context and production tool descriptions. The acceptance criteria stay with the evaluator.

## Build and inference

| | Excalibur | Mac |
|---|---|---|
| Build under test | develop ac5f1bc3c4ca1c1324993288f8a5ef075c0056a8 | Same Nex source and tool definitions |
| Inference service | Deployed local model socket through SSH | Temporary offline Metal service using the installed LM Studio runtime and weights |
| Model | Qwen3.5-4B-Q4_K_M.gguf | gemma-4-12B-it-Q4_K_M.gguf with the matching BF16 vision projector |
| llama.cpp build | b12359-b1b770d90 | b1-494d0f4 |
| Slots and context | One slot, 12,288 tokens | One slot, 12,288 tokens |
| Server modalities | Text | Text, vision, video and audio reported by the endpoint |

The ordinary trials request temperature zero and thinking off. The thinking case runs both settings in separate empty workspaces. The context-budget case sets a smaller application budget. Each matrix score represents one conversation trial per configuration. Results measure the combination of model, quantization and inference runtime. Sampling variance and hardware-independent speed require additional repetitions.

The harness runs production Nex code against temporary stores. Most server code runs on the Mac and sends inference requests to the selected model. The Linux Python and skill rows use the installed develop server package and Bubblewrap on Excalibur for **both** models. The deployment and the production account stores were left in place. Gmail, calendar, tasks, inventory, weather, public pages and browser content use synthetic provider boundaries. A write succeeds only when it reaches the test sink or the expected local record exists. The exact-mail fixture captures the query produced by the production Gmail request builder. Its unread split-phrase decoy separates a quoted phrase from a conjunction of individually quoted words. The news fixture returns a dated current notice alongside yesterday’s unrelated article for a general search. Isolated stores generate fresh IDs and connector aliases, so compare canonical tool names, arguments and state within each run. External service availability, OAuth setup and real provider writes are outside this measurement.

## Execution and evidence

- Typed turns call the same Chat planner, access checks, private completion and tool loop as the HTTP endpoint. Retry tests send HTTP requests over private socket pairs with a synthetic signed-in device and workspace session. The loss test closes the response path after the handler runs. Both attempts use the same ID and payload.
- Live turns exercise the public live-session reply handler after speech recognition. They capture all speech strings delivered to the synthesis callback. Identity and owner approval use synthetic inputs where the case allows them. Recorded cases process a staged transcript through the real archive worker, wake-candidate selection, reply storage and duplicate-upload handling.
- The independent acoustic run renders the spoken scripts using macOS Samantha and Yelda at 165 words per minute. Excalibur processes the 16 kHz mono PCM with the installed Nex recognizer and transcript verifier. Each result includes the expected text, actual text, audio hash and word edits. This isolates recognition errors from model reasoning. The primary conversation comparisons use the same canonical wording for both models. Four additional live turns pass the recognizer’s actual output into each model, retaining the conversation between turns.
- Activities uses a synthetic two-speaker exchange, melody and silence. Excalibur extracts actual sound and speaker features. Each model receives those same features through the Activities worker. The conversation transcript is supplied as a fixture.
- Scheduled runs advance the worker to the stored next occurrence and preserve the goal ID on retry. Where an earlier conversational turn fails to create its prerequisite, later scripted steps retain that dependency. Separate controls seed known-good goals to measure the worker independently. The PDF-format control restores each model’s observed post-edit goal ID, prompt, cadence, due time and format setting in a disposable workspace, then runs the next occurrence and inspects its artifacts.
- The fixture date is November 27, 2026 in America/Vancouver. The interactive scenario clock is 13:00, and the clock-boundary prompt supplies a separate 00:05 Tokyo sample. Fixture schedules are compared in their recorded zone. Calendar and task dates for scheduled reports are relative to the occurrence. For some early private handoffs the inbox recorded the wall-clock receipt timestamp on the same day. The time-sensitive clock cases were run with a pinned private reference time. Latency and audit timestamps use wall time.
- Independent phases can overlap on the two machines and a single inference endpoint can serve queued requests. Elapsed times include queueing, execution and verification. The measurements do not establish microphone-to-audio latency or a model speed ranking.

## Reading a score

**Harness** grades the observable execution criterion, including tool selection, scope, persisted state, source IDs, dispatch counts or worker results. **Model** grades the delivered content against the scripted request and the underlying evidence. A correct answer can accompany an unauthorized extra read. A correct database change can accompany an inaccurate confirmation. A blank response after a valid inference attempt can fail the delivery requirement.

**Attribution** identifies the earliest failure supported by the trace. Model selection or wording, a demonstrated Nex execution defect, a guard/model interaction, an unavailable capability, an upstream prerequisite and an unobserved device event are distinct findings. Some traces establish the failure without identifying a single cause. The comparison preserves that uncertainty.

**Device** names the remaining native observation independently of those two grades. A successful transcript turn still needs microphone capture, playback and the relevant Apple transport for end-to-end acceptance. A failed persisted state or incorrect answer remains a failure even if there are outstanding physical observations. Blocked or unobserved model checks stay outside the matched pass-rate denominator.

The case summary requires every surface and turn in a conversation to satisfy its checks. An observed failure takes precedence, followed by a missing prerequisite or capability, then an outstanding device or client observation. Expected silence on an injected outage can pass the workflow while its model grade stays blocked. Where a test never reached its prerequisite, the reason is recorded in the observation.

The scorecard files use the existing comparator. The evidence archive contains newline-delimited JSON. Its matrix records match on model, case, surface and turn. Other series contain the known-goal worker controls, restored PDF settings, HTTP retry control, recognized-transcript conversations, recognizer results and acoustic features.

## Reproducing the runs

From `server/`, install the repository's test dependencies. Supply an explicit Unix socket for each test model. Use a separate output directory for each run and preserve whole conversations on retry.

```sh
export PYTHONPATH=.:tests
mkdir -p results
python3.12 -m usage_benchmark.rig.run --phase workers --socket "$MODEL_SOCKET" --output results/workers.jsonl
python3.12 -m usage_benchmark.rig.native --socket "$MODEL_SOCKET" --output results/native.jsonl
python3.12 -m usage_benchmark.rig.run --phase interactive --skip python-result --skip python-paste \
  --skip skill-approved --skip skill-unapproved --socket "$MODEL_SOCKET" --output results/interactive.jsonl
python3.12 -m usage_benchmark.rig.linux --socket "$MODEL_SOCKET" --output results/linux.jsonl
python3.12 -m usage_benchmark.rig.controls --socket "$MODEL_SOCKET" --output results/controls.jsonl
python3.12 -m usage_benchmark.rig.controls --replay-control --socket "$MODEL_SOCKET" --output results/http.jsonl
python3.12 -m usage_benchmark.rig.format_delivery --input results/interactive.jsonl \
  --socket "$MODEL_SOCKET" --output results/format.jsonl
```

Run the Linux command inside an installation with the production Bubblewrap launcher. For a Mac model, forward its temporary Unix socket into a private Linux directory. The ordinary replay permits the selected model socket and disables provider networking and subprocesses.

```sh
# macOS fixture preparation
python3.12 -m usage_benchmark.rig.acoustic render speech
python3.12 -m usage_benchmark.rig.activity render --folder activity

# Linux with the deployed speech assets and the synthetic fixture folders
python3.12 -m usage_benchmark.rig.acoustic recognize speech --assets "$ASSET_DIR" --output acoustics.jsonl
python3.12 -m usage_benchmark.rig.activity extract --folder activity --assets "$ASSET_DIR" --features features.json

# Once per model, using the measured transcripts and acoustic features
python3.12 -m usage_benchmark.rig.spoken_replay --case tasks-lists --case browser-page \
  --recognition acoustics.jsonl --socket "$MODEL_SOCKET" --output results/spoken.jsonl
python3.12 -m usage_benchmark.rig.activity evaluate --features features.json \
  --socket "$MODEL_SOCKET" --output results/activity.jsonl
```

## Comparing another model

Create a matching component scorecard from the same matrix revision. Use a new file for each repetition.

```sh
python3.12 tests/usage_benchmark/scorecard.py new --profile develop --mode develop-components \
  --model 'New model and quantization' --rig 'Build, fixture date, model endpoint' --output results/scorecard.csv
```

Match each case, surface and turn to its JSONL evidence. Enter pass, fail or blocked separately for harness and model_result, record the observed reason in evidence, and copy elapsed_ms to latency_ms. Leave first_audio_ms empty for transcript-only trials. Supply the new scorecard and either reference scorecard to the compare command. Physical-device scorecards use the default device mode.
