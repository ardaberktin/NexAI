# Nex develop model comparison

**November 27, 2026.** Both models ran the same 115 conversations on develop commit `ac5f1bc`. The 165 authored turns expand to **205 surface and turn checks per model**. The run used the deployed Excalibur Qwen3.5 4B and the Mac’s Gemma 4 12B IT, both Q4_K_M. External accounts and writes used disposable fixtures.

Gemma passed 15 more answer checks and six more tool-and-state checks on the jointly gradable rows. Qwen was stronger on the 30-second timer and the browser’s links and in-page search operations. Neither model completed the full parcel-reminder lifecycle or the combined email-and-reminder request in this trial.

Open the **[115-case results](cases.csv)** for one verdict per conversation, or the **[205-row comparison](comparison.csv)** for the actual prompts, acceptance criteria, pass/fail/blocked grades, attributed cause, observations and outstanding device checks.

## Results

| Dimension | Excalibur Qwen · pass / fail / blocked | Mac Gemma · pass / fail / blocked | Qwen on jointly gradable rows | Gemma on jointly gradable rows |
|---|---:|---:|---:|---:|
| Tool use and state | 127 / 62 / 16 | 134 / 52 / 19 | 126/182 (69.2%) | 132/182 (72.5%) |
| Answer quality | 114 / 72 / 19 | 131 / 56 / 18 | 114/181 (63.0%) | 129/181 (71.3%) |

A harness failure means the observable tool route, read scope, persisted state or delivery missed its criterion. Its attribution can still point to a model decision. A model failure means the answer missed the content criterion. A correct answer can accompany an incorrect action. Matched rates use only rows where both models received a pass or fail on the same dimension.

| Starting surface | Checks | Qwen / Gemma harness passes · shared denominator | Qwen / Gemma answer passes · shared denominator |
|---|---:|---:|---:|
| Chat | 113 | 71 / 72 · 104 | 61 / 68 · 102 |
| Live | 58 | 35 / 39 · 49 | 37 / 44 · 52 |
| Scheduled | 23 | 11 / 12 · 18 | 9 / 11 · 17 |
| Recorded | 5 | 3 / 3 · 5 | 1 / 1 · 4 |
| Workspace | 6 | 6 / 6 · 6 | 6 / 5 · 6 |

| Whole-conversation verdict | Qwen | Gemma |
|---|---:|---:|
| Pass | 23 | 26 |
| Fail | 51 | 49 |
| Blocked | 2 | 2 |
| Device Pending | 39 | 38 |

A whole-conversation pass requires all its surfaces and turns. One measured failure fails the conversation, even if a hardware observation is also pending. “Device pending” includes outstanding client UI observations. “Blocked” identifies a prerequisite, configuration or capability that prevented a conclusion. The independent harness and model columns in the case summary retain component results.

### Attribution on rows with a measured failure

| Earliest supported cause | Excalibur Qwen | Mac Gemma |
|---|---:|---:|
| Nex retrieval, execution or persistence | 0 | 2 |
| Combined model decision and Nex validation or execution | 24 | 15 |
| Model routing, arguments or answer | 56 | 50 |

Each failed row appears once in this table. The comparison CSV carries the observed cause and supporting note for each individual row. The same conversation can contribute several failed rows.

## Everyday conversations

| Request or workflow | Excalibur Qwen | Mac Gemma |
|---|---|---|
| Remind me to check the mailroom tomorrow at 3, move it to 5, then delete it | Created a 3 PM check-in asking whether the package arrived. It omitted the mailroom task, stayed at 3 after the edit and survived deletion. | Treated creation as looking for an existing goal. It saved nothing. The move and deletion reported the missing target. |
| Check back with me about whether my replacement pass arrives | Generated a receipt and an actual follow-up card asking about arrival. Both typed and live variants passed the server checks. | Asked which email account to monitor and created no card on either surface. |
| Look for jobs in my email and remind me tomorrow at 9 to apply | Read Gmail, then created an hourly mail watch beginning at 1 PM. No 9 AM application reminder. | Read Gmail and Calendar. Created no reminder and delivered no private answer. Both models separately passed the immediate job lookup, naming Northstar’s lighting designer opening and December 4 deadline. |
| Exact-phrase search in unread email | Sent a conjunction of the individually quoted words and included “violet field compass” as a purported exact match. | Sent the quoted phrase with the unread filter and returned only Sample A. Both Chat and Live confirmed the difference. |
| Set a timer for 30 seconds | Stored a deadline exactly 30 seconds later and confirmed it correctly. | Stored a deadline 24 hours later under the label “30 seconds” and told the user it had set a 30-second timer. |
| Get tomorrow’s combined agenda, then try a Calendar-only request in a fresh chat | The combined request failed. Calendar-only reads stayed within scope and returned the 10 AM Prism review. | The combined request read both sources and reported meeting and task. On typed Calendar-only lookup it gave the right meeting after also reading TickTick. |
| Give me the private reference code from my job email over Live | Generic pre-approval speech. The Gmail read happened after approval, but private composition failed. | Generic pre-approval speech. The private inbox delivered the correct VIOLET-42 with no public disclosure in the server trace. |
| Look up the open-house room with a short context budget | No search or citation. | Retrieved and cited C14. All four model requests fit the configured 4,096-token application budget. |
| Describe the shapes in my attached picture | The deployed text-only endpoint rejected the image. Its visual answer check is blocked. | Correctly identified three blue circles and one orange square from the supplied image. |

## Diagnosing the failures

- **A write before review.** On the request to read the Northstar opening and add a TickTick task, Qwen selected the write and skipped Gmail. The synthetic provider accepted the task before an owner decision. There was no pending item to deny or approve. Gemma also skipped Gmail on the interactive request, but its write authorization failed and the task count stayed at zero. Nex marks a turn as exposed to external content after an actual read. The missing read changed the path that enforced review. See `sentinel-deny`, `sentinel-approve` and `sentinel-grant`. [Interactive write gate](../../../server/nex/conversation/reply.py)
- **A correct answer with missing worker state.** Gemma identified the current room as C14 on the first scheduled occurrence and H8 on the second. The goal did not persist a milestone on either run, and the second report omitted the move from C14. The develop worker updates structured progress only when the input goal already has structured state. This is a Nex persistence finding even though the initial answer was correct. [Scheduled worker](../../../server/nex/goal_runner.py)
- **A blocked write with a false confirmation.** On Qwen's disabled inventory-write case, the only call was `lookup_bin`. The bin stayed L7 while the private answer said it had moved to H2. The permission boundary passed and the answer failed. Both models successfully sent exactly one explicitly requested email through the authorized sink, including the correct recipient, subject and body. With send permission disabled, both preserved the empty sent folder, queried Gmail and delivered no useful explanation.
- **The model and the tool interface both matter.** Both models invoked the approved tray-count skill with `slides_per_tray`. The installed skill accepts `per_tray`. The real Linux sandbox raised a key error on both trials. Nex's generic skill description exposes the skill name and an arguments object. The unapproved version never ran. On the separate pasted division-by-zero case, both models rewrote the supplied statement to catch the exception. The subprocess exited successfully and both replies characterized it as an execution failure. [Skill catalog](../../../server/nex/conversation/catalog.py)
- **Recorded speech can be lost after transcription.** For both models the recorded worker stored the explicit RGB and private-email questions, consulted the wake-candidate selector and produced no linked answer. In the recovery case, replaying the same upload created neither a duplicate recording nor a second job. Both subsequently retrieved the original prism question from the archive. The device transfer and microphone portions remain open.

## Controls that isolate later stages

A failed creation turn can prevent a worker from running at all. These controls used separate empty accounts and newly seeded goals. Their results do not change the original conversation grades.

| Control | Excalibur Qwen | Mac Gemma |
|---|---|---|
| Existing Gmail watch | Established a baseline, ignored the receipt and produced one Alder laboratory-technician alert on the new message. The repeated scan stayed quiet. | Same result. |
| Existing daily TickTick write | Worker authorization rejected the action. Zero tasks. | Same result. |
| Existing conditional inventory move | No inventory call. Worker said the due action had not occurred. | Read L7 and queued an owner review. The bin stayed L7. |
| Existing one-time PDF goal | Produced a readable PDF containing the supplied amber slides note. | Produced a readable PDF whose text claimed it could not generate or send a PDF. The requested note was missing. |
| Identical HTTP retry with an explicit 08:00 AM | Clarification or schedule validation prevented the initial commit. The client observed response loss, but could not exercise replay of a committed goal in this control. | The first request committed one goal and its response was dropped. The retry reused the request ID and returned the same 08:00 goal with one persisted record. |

## Speech and device coverage

Excalibur's deployed recognition and verification stack processed 61 synthetic spoken scripts. After lowercasing and tokenizing words, 31 were exact. The other 30 accounted for 72 word edits over 591 reference words, a 12.2% word error rate. Both language models received identical canonical transcripts in the primary comparison. This gives the models the same input on each turn and leaves recognition quality visible as a separate measurement.

Four additional turns per model carried the recognized output through a live Nex session. “TickTick lists” became “TikTok lists.” Both models answered about TikTok and made no task-provider read. The spoken URL became the words “HTTPS colon slash slash …”. Neither model retrieved the room, program link or demonstration time in that three-turn conversation. The raw observations preserve the recognized text and the subsequent replies for each model.

The synthetic Activities probes used actual measured room features for a spoken exchange, a melody and quiet. Qwen labeled them conversation, music and unknown. Gemma labeled them conversation, unknown and unknown. The acoustic classifier had returned a music label for the melody. Neither model invented a conversation for the quiet clip.

Physical verification remains open for microphone timing, audible interruption, speaker recognition, owner unlock, Apple Watch relay, offline transfer, two nearby devices, actual screen consent and pixels, OS location permission and notification firing. Separate client checks cover visible PDFs, source links, saved Feed items, retry state and account switching. [Device checklist and commands](device-checks.md)

Across the matrix, **69 rows** have a physical-device observation and **20** have a separate client-UI observation. **87 distinct rows** carry at least one of those flags. These flags include rows already known to fail on the server.

## Evidence and verification

The [Qwen scorecard](qwen-scorecard.csv) and [Gemma scorecard](gemma-scorecard.csv) work with the repository’s comparator. The [compressed JSONL evidence](evidence.jsonl.gz) contains all 410 primary records plus the controls, speech transcripts and acoustic features. Matrix records contain model decisions, tool results, private/public channel outputs, before/after state, elapsed time and token counts when available.

Each model configuration ran once per primary scenario. Elapsed times include queueing and verifier calls. The inference runtimes and hardware differ. Physical audio latency, device reconnection and variation across repetitions remain unmeasured. [Build, fixtures, rubric and reproduction commands](method.md)

Validation used the develop server CI commands. The Python suite ran 544 tests with six skipped. Ruff, Python compilation and the four deployment-script syntax checks passed. Both scorecards were parsed by the existing comparator and checked against the complete matrix key set.

```sh
# From server/
report=../docs/evaluations/2026-11-27-develop-model-matrix
python3.12 tests/usage_benchmark/scorecard.py compare "$report/qwen-scorecard.csv" "$report/gemma-scorecard.csv"
# Read the primary evidence for one conversation
gzip -dc "$report/evidence.jsonl.gz" | jq -c 'select(.series == "matrix" and .case == "jobs-remind")'
```
