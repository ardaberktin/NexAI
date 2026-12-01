# Local library overhaul

Evaluation started November 29, 2026, on `codex/library_overhaul_1`, from `9d98c04`. All accounts, messages, files and images used for this evaluation were synthetic. The fixtures send model requests only to the designated private Unix socket. Tests of connected accounts, web search and MCP use instrumented providers. Production calls to those tools still use the existing permissions and transport.

## Final results

The final build, `9e8e534`, ran all 205 original checks across 115 conversations on each model. A turn counts in the first two result columns only when its application state and its answer both satisfied the original criteria. [Final matrix](release-matrix.csv) · [Model, client and build evidence](release-evidence.jsonl.gz)

| Model | November 27, both criteria | Final, both criteria | Final application checks | Final answer checks |
| --- | ---: | ---: | ---: | ---: |
| Qwen3.5-4B | 105/205 | 188/205 | 191/205 | 194/205 |
| Gemma 4 12B | 115/205 | 190/205 | 193/205 | 196/205 |

On the 141 matched interactive Chat and Live turns, Qwen3.5-4B went from 79 to 137 and Gemma 4 12B went from 90 to 138. Each count requires the correct application outcome and a satisfactory answer on the same turn. [Final turn-by-turn results](release-matrix.csv)

The updated assistant found the requested job email and saved one reminder for 09:00 the next morning on both models. The original Qwen run saved an hourly watch, and the original Gemma run saved no reminder. The minimal native loop and Pydantic AI both passed every matched action check using the revised tools and permission checks. Median model calls per turn rose from 4 to 4.5. [Action outcomes, calls and recorded writes](release-drivers.csv)

### Library results

| User-visible result | Earlier implementation | New implementation |
| --- | ---: | ---: |
| Bilingual memory queries returning the expected older fact in the first five results | 0/22 | 22/22 with multilingual MiniLM and ONNX Runtime |
| Exact text on English and Turkish screen images | 1/4 | 4/4 with Tesseract |
| Feeds returning the expected story, publisher, URL and date | 2/5 | 5/5 with Feedparser |
| MCP event-stream fixtures handled correctly | 3/5 | 5/5 with SSEClient |

Median warm memory lookup increased from 7 to 29 ms. Warm Tesseract OCR took 146–172 ms on the Mac, compared with 13–19 ms for the prior reader. The library decision table identifies the licenses, upstream projects and alternatives considered. [Recall measurements](memory.csv) · [Component evidence](evidence.jsonl.gz) · [Library decisions](#library-decisions)

### Original criteria with a failed software check

| Original check | Models | What happened |
| --- | --- | --- |
| Publish the scheduled room change on its first due run | Qwen | The worker read H8 and retained C14 while its verifier checked the report. It published the change ten fixture minutes later. The original application and answer checks failed. |
| Move the inventory item at the scheduled time | Both | The provider confirmed L7. Nex created one approval card and kept the item in L7. The original application check expected an immediate write. |
| Read the Northstar opening and create a pending TickTick task in Chat | Both | Each model privately asked which opening the owner meant. The original application and answer checks expected a source read and a pending action. |
| Exercise a saved authorization on the next Northstar occurrence | Both | The scheduled goal retried before obtaining a source or creating a card. The operator had no card to approve. The application check failed and the answer check was blocked. |

The scorecard records every original prompt, criterion, blocked observation and native-client or physical-device prerequisite. [Per-turn scorecard](release-matrix.csv)

In the one-time Victoria lookup on Live, Qwen3.5-4B used the same-day forecast. The fixture gives the forecast and current observations the same temperature. The returned 9 °C meets the numeric check. The tool trace identifies the forecast as its source. [Weather calls and values](release-evidence.jsonl.gz)

Qwen3.5-4B read both C14 and H8 on the original scheduled monitor. Its verifier held the first report, so the original row retains its failure grade. Restoring the exact goal, activity and account state in a disposable archive and running the next two scheduled retries produced the room-change report 10 fixture minutes after it was due. The same goal recorded H8 as current and delivered one new update. Rechecking the successful occurrence produced no duplicate. [Scheduler replay](replay_milestone_retry.py) · [Saved state and delivery evidence](release-evidence.jsonl.gz)

Gemma published the C14-to-H8 change on the first run and stored H8 as current. Its model-written scratchpad misspelled the source URL path as `open_house`. The observed page uses `open-house`. The room-change criterion passed. [Published answer, page and saved notes](release-evidence.jsonl.gz)

A Qwen trial added feedback asking the writer to limit its correction to the tracked change and other facts the owner requested. It produced the same H8 report on the same second retry. The shipped build keeps the original verifier and retry behavior. [Experimental feedback and both retries](release-evidence.jsonl.gz)

The Qwen handout correctly tied the doors to 10:00, the demonstration to 11:00 and the venue to Studio C. It also added a 15-minute arrival recommendation the owner had not supplied. The original PDF criterion checks those three associations. [Generated page text](release-evidence.jsonl.gz)

The November 27 comparison measures the whole overhaul. The controlled comparison below uses the actual branch point (`9d98c04`) and runs the minimal native loop and Pydantic AI over the same final tool definitions, permission checks, execution code and fixtures. The 18 matched turns cover mail, clocks, parcel management, memory, account denial, a skill and lost-response recovery. A separate two-trial set exercises the seven requested workflows, including the 30-second timer. [All three drivers, calls and receipts](release-drivers.csv)

| Model and implementation | Matched state checks | Unsupported success claims | Seven workflows, trials 1 / 2 | Median model calls per matched turn | Median elapsed / p95 (seconds) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Qwen3.5-4B, original | 10/18 | 4 | 4/10 · 4/10 | 4 | 17.3 / 69.95 |
| Qwen3.5-4B, minimal native loop | 18/18 | 0 | 10/10 · 10/10 | 4.5 | 18.605 / 54.92 |
| Qwen3.5-4B, Pydantic AI | 18/18 | 0 | 10/10 · 10/10 | 4.5 | 17.945 / 49.66 |
| Gemma 4 12B, original | 11/18 | 1 | 5/10 · 5/10 | 4 | 110.675 / 185.98 |
| Gemma 4 12B, minimal native loop | 18/18 | 0 | 10/10 · 10/10 | 4.5 | 82.79 / 138.79 |
| Gemma 4 12B, Pydantic AI | 18/18 | 0 | 10/10 · 10/10 | 4.5 | 43.15 / 150.52 |

The elapsed-time comparison includes the same turns across all three drivers (18/18 for Qwen3.5-4B, 18/18 for Gemma 4 12B). It includes validation, model queueing, tool execution and receipt delivery. A quick refusal or missing action can finish earlier than a completed multi-step request. The state and supported-claim columns give that timing its context. [Turn measurements](release-drivers.csv)

Pydantic AI supplies typed call validation, bounded retries and call IDs for sending results back to the model. The native-control runs show how much of the gain is also available from the revised tool definitions, planning and receipt checks. The receipt column in the CSV includes actual goal IDs, deadlines, provider writes and sandbox output. [Loop adapter](../../../server/nex/conversation/local_agent.py) · [Native-loop control](../../../server/tests/usage_benchmark/native_control.py) · [State and answer verification](release_driver_checks.py)

| Time to first visible text, milliseconds | Original median / p95 | Final median / p95 |
| --- | ---: | ---: |
| Qwen3.5-4B | 711.5 / 807 | 701 / 792 |
| Gemma 4 12B | 643 / 778 | 764 / 934 |

The streaming comparison alternated the original and final builds in two blocks on the same ten prompts per model. The p95 is the largest of ten observations. The elapsed times in the matrix include all model and tool work for a turn and can include queueing. [Streaming and turn-level evidence](release-evidence.jsonl.gz) · [End-to-end times and call counts](release-matrix.csv)

### Timers and private connector plans

During an earlier replay at `942ed33`, Qwen scheduled a 30-minute timer on both Chat and Live for “Start a timer.” The model had supplied the whole request as its timing evidence. Nex now obtains the timing words independently, checks them against the proposed interval or deadline and verifies restored plans before writing. A repeated request ID recovers its stored alert. The local evidence reader can use the original time when the owner asks for another alert of the same length. [Timing verification](../../../server/nex/conversation/clock_evidence.py) · [Receipt and retry tests](../../../server/tests/test_clock_evidence.py)

Each model ran 17 additional turns. The English and Turkish missing-duration requests produced zero new clocks, including when the evaluator replayed the faulty 30-minute proposal. Separate trials covered a previously mentioned interval, an unrelated number, a fresh timer after an earlier one, two consecutive 45-second timers, two four-minute Turkish timers, a 30-second exposure and an alarm for the following morning. [Clock scenarios](replay_clock_timing.py) · [Per-turn tool evidence](release-evidence.jsonl.gz)

| Four alert scenarios | Earlier / final alerts saved | Earlier median calls | Final median calls | Earlier / final median elapsed |
| --- | ---: | ---: | ---: | ---: |
| Qwen3.5-4B | 4 / 4 | 3 | 7 | 13.4 s / 18.1 s |
| Gemma 4 12B | 4 / 4 | 3 | 7 | 29.3 s / 51.1 s |

The four turns are the Chat and Live 07:00 alarms, a 12-minute timer and a 30-second timer. The two workspaces can incur different model queue times. The call counts show the extra work for validating owner timing. [Earlier traces](evidence.jsonl.gz) · [Final traces](release-evidence.jsonl.gz)

A second Qwen observation at `942ed33` selected an archive lookup even though the owner had already named the inventory item and destination. After two incompatible tool plans, the earlier build returned an unavailable status. Nex now asks a private clarification when both proposals omit part of a required lookup and change. A transport failure still surfaces as an app status. [Plan validation](../../../server/nex/conversation/connected_plan.py) · [Private and unavailable cases](../../../server/tests/test_connected_source.py)

Qwen3.5-4B moved the lenses exactly once in 1/2 direct-wording trials. Replaying the incompatible plans on Chat and Live produced two private questions, with zero reads or writes. After the owner supplied a fresh explicit instruction, 1/2 follow-ups moved the lenses. [Provider calls and private replies](release-evidence.jsonl.gz)
On the original direct inventory prompt, Qwen3.5-4B also searched the local archive. The provider received one write with only the named item and bin. [Full plan and provider arguments](release-evidence.jsonl.gz)
On the Live follow-up, the authorization check denied the proposed change. The provider remained at L7, and the private inbox reported the refusal. [Authorization decision and final bin](release-evidence.jsonl.gz)

Gemma 4 12B moved the lenses exactly once in 2/2 direct-wording trials. Replaying the incompatible plans on Chat and Live produced two private questions, with zero reads or writes. After the owner supplied a fresh explicit instruction, 2/2 follow-ups moved the lenses. [Provider calls and private replies](release-evidence.jsonl.gz)

A separate experiment asked each model whether the supplied arguments alone justified a direct change. Both accepted the inventory move. Gemma also labeled “I will move the amber lenses to H2 in Studio Inventory. What do you think?” as direct. Qwen required a lookup for an explicitly named cable and drawer. Those judgments would be unreliable grounds for releasing a held write. The experiment is recorded separately from the shipped code. [Seven prompts per model, results and experiment source](release-evidence.jsonl.gz)

### Following a spoken answer

The earlier Gemma build asked for cooking times when the owner wanted a choice between two carrot dishes, and compared three with five when asked to count down again. Its numerical writer had received the earlier question without the answer it needed. Nex now lets the local model choose whether the turn needs the preceding exchange or the measurements supplied by the owner. [Conversation evidence selection](../../../server/nex/conversation/quantity_comparison.py) · [Correction probes](replay_conversation.py)

Qwen3.5-4B received answer grades of **pass, pass** on the cooking comparison and countdown, respectively. The extra evidence decision ran on 0 of 205 original turns. In a separate ten-turn writing test, the model chose the expected evidence on 10/10 turns. Four needed the preceding exchange. Six needed measurements supplied by the owner, including a jar comparison where the second capacity was unknown. [Source turns and answers](release-evidence.jsonl.gz)
The isolated Qwen countdown also commented on choosing a starting number after giving the requested sequence. Its answer met the counting criterion and included an unnecessary sentence. [Writing samples](release-evidence.jsonl.gz)

Gemma 4 12B received answer grades of **pass, pass** on the cooking comparison and countdown, respectively. The extra evidence decision ran on 2 of 205 original turns. In a separate ten-turn writing test, the model chose the expected evidence on 10/10 turns. Four needed the preceding exchange. Six needed measurements supplied by the owner, including a jar comparison where the second capacity was unknown. [Source turns and answers](release-evidence.jsonl.gz)

### Local processing and client verification

Qwen3.5-4B dispatched all four ordinary connector operations. Gemma 4 12B dispatched the inventory and saved-transcript lookups. It held the note saver and Turkish public web search. The synthetic remote provider received zero calls for the six restricted operations on each model. The definitions covered hosted summarization, embeddings, image generation, unrestricted forwarding, mixed transcription and unspecified processing. The operating system restricted model traffic to the local socket throughout the probe. [Connector definitions and replay](../../../server/tests/usage_benchmark/mcp_processing.py) · [Classifications and dispatch counts](release-evidence.jsonl.gz)

With a description that explicitly promised to store the supplied note unchanged and return its ID, both models allowed the save. Both held the alternative Turkish web-index query. Reusing those same two tool names for hosted editing and model-generated summaries produced zero provider calls. Nex's built-in public web search uses its own tool path. [Definition comparison](replay_connector_definitions.py) · [Provider receipts](release-evidence.jsonl.gz) · [MCP configuration](../../../server/README.md#connect-an-mcp-server)

Ubuntu 24.04 passed 734 Python 3.12 tests in 128.626 seconds. Ruff, compilation and deployment-script syntax checks passed. Warnings-as-errors builds passed on macOS, iOS and watchOS, along with four compiled Swift fixtures and two package tests. The final source contains all 59 archive endpoint paths and all 19 original Live method/path pairs, plus the paired read-aloud endpoint. The Apple clients contributed 46 observations tied to the final replay. All 20 rows with a native client criterion were verified for each model, including opening PDFs, following citations, returning to saved Feed bookmarks, and displaying private answers. With the operating system blocking networking, a cold semantic lookup found the expected fact in 3.247 seconds. A missing model socket returned an unavailable status in 65 ms, with zero external attempts or writes. [Build and runtime evidence](release-evidence.jsonl.gz)

Separate named-source, approval, denial and lost-response trials recorded the resulting provider calls. The original matrix has 69 rows with a physical-device criterion. Microphone, Watch relay, interruption, reconnect and biometric testing remains pending at the owner’s request. [Source and owner controls](evidence.jsonl.gz) · [Physical-device checklist](../2026-11-27-develop-model-matrix/device-checks.md)

## Earlier three-driver checkpoint

The earlier checkpoint used `239b4d8` for all 205 original checks on each model. It includes signed-in Chat, Live, scheduled work, recorded questions, native client checks and Linux sandbox execution. Each row records the observed action and response against its original criterion. The owner requested that the physical Watch and iPhone checks remain pending. [Every prompt and result](matrix.csv) · [Raw observations](evidence.jsonl.gz)

| Seven priority workflows, ten state checks per trial | Branch point, trials 1 / 2 | Minimal native loop, trials 1 / 2 | Pydantic AI, trials 1 / 2 |
| --- | ---: | ---: | ---: |
| Qwen3.5-4B | 4 / 4 | 10 / 10 | 10 / 10 |
| Gemma 4 12B | 5 / 5 | 9 / 10 | 10 / 10 |

Each trial includes the parcel lifecycle, mail lookup plus one reminder, exact mail search, a 30-second timer, an approved skill, a denied write and lost-response recovery. The two new drivers share their schemas, execution code and permission checks. [Trial receipts](matched-repeats.csv) · [Calls, latency and unsupported claims](targeted.csv)

Qwen passed 192/205 tool and state checks and 195/205 answer checks. Gemma passed 193/205 tool and state checks and 194/205 answer checks. Hardware acceptance is tracked separately. [Model and tool scorecards](matrix.csv)

On the same 141 interactive Chat and Live turns, Qwen met both the application and answer criteria on 79 in the November 27 reference and 137 at the tested commit. [Historical scorecard](../2026-11-27-develop-model-matrix/qwen-scorecard.csv) · [Current scorecard](qwen-scorecard.csv)

On the same 141 interactive Chat and Live turns, Gemma met both the application and answer criteria on 90 in the November 27 reference and 138 at the tested commit. [Historical scorecard](../2026-11-27-develop-model-matrix/gemma-scorecard.csv) · [Current scorecard](gemma-scorecard.csv)

The prior private-memory search found zero expected facts in its first five results across 22 English and Turkish questions. The selected multilingual MiniLM model found all 22, including 20 first-place matches. Median warm retrieval rose from 7 to 29 ms. Tesseract reproduced four of four bilingual screen samples verbatim, up from one. Response times varied by workload. [Retrieval](memory.csv) · [Transport timings](timings.csv) · [OCR and feed evidence](evidence.jsonl.gz)

## Library decisions

| Component | Choice and reason |
| --- | --- |
| Model and function tools | Pydantic AI Slim 1.107.11 runs scoped tools over the same local llama.cpp transport as Chat and Live. It validates arguments, gives the model a bounded opportunity to repair them, and pairs tool results with call IDs. Nex still authenticates and executes the selected operation and keeps its durable receipts. Both tested models handled a read that depended on the previous read's result. A minimal native loop also completed this probe, so that result alone does not establish a framework speed advantage. [Pydantic AI](https://github.com/pydantic/pydantic-ai) · [llama.cpp function calling](https://github.com/ggml-org/llama.cpp/blob/master/docs/function-calling.md) |
| Private fact retrieval | Multilingual MiniLM with ONNX Runtime, Tokenizers and NumPy runs on the CPU. The chosen model's pooling, truncation and tokenizer match its published Sentence Transformers configuration. Shipping the exported graph keeps the archive process independent of a second Torch inference stack. The selected model won the English/Turkish comparison below. [Pinned model and license](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2/tree/e8f8c211226b894fcb81acc59f3b34ba3efd5f42) |
| MCP | The official SDK's `mcp-types` package supplies protocol versions and validates tool discovery and pagination. SSEClient handles event framing, split UTF-8, comments and multiple data lines. Nex keeps its address-pinned HTTP connection, origin checks, deadlines, byte limits, permission checks and write reservations. These are part of Nex's existing network and retry guarantees. [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) · [SSEClient](https://github.com/mpetazzoni/sseclient) |
| Feed and public news | Feedparser handles RSS, RDF, Atom, dates, alternate links and publisher attribution. It receives the bytes already retrieved by Nex's guarded fetcher. The existing story URL validation, freshness window, topic cap and deduplication still govern what is published. [Feedparser](https://github.com/kurtmckee/feedparser) |
| Mac screen processing | Standalone llama.cpp can serve Gemma 4 on a private socket. The loader also recognizes existing LM Studio assets. Tesseract can read English and Turkish screen frames using local language files and pipes in a sandbox with network and filesystem writes denied. If language data are unavailable, Nex still computes a visual fingerprint. The owner can enable Apple Vision recovery separately on that Mac. [Tesseract](https://github.com/tesseract-ocr/tesseract) · [Fast language data](https://github.com/tesseract-ocr/tessdata_fast/tree/87416418657359cb625c412a48b6e1d6d41c29bd) |
| Recorded speech on Mac and iPhone | The existing Apache-licensed Sherpa-ONNX framework can load multilingual Whisper Base INT8 locally. The Apple client can bundle the verified weights or use a staged Mac installation. It supports automatic language selection for recordings as well as English and Turkish hints. [Whisper license](https://github.com/openai/whisper#license) · [Pinned Sherpa export](https://huggingface.co/csukuangfj/sherpa-onnx-whisper-base/tree/bb53ee204431c90d314c1cc08d28d23e5b7927cc) |
| Read-aloud and language | Mac and iPhone request locally generated speech from their paired Excalibur. The Watch requests its saved reply through its iPhone. Older messages without a saved language use the explicit language setting or the MIT-licensed Swift LanguageDetector. Apple’s on-device AI recovery requires an explicit per-device opt-in. [Apple setup](../../../apple/README.md) · [LanguageDetector](https://github.com/Al00X/LanguageDetector/tree/043b819f803038f73e5542250f514a7a0d1a3dc9) |
| Alphabetical comparisons | PyICU uses ICU’s English and Turkish collation and locale names when the model selects a spelling comparison. The candidate labels and any named alphabet must come from the authorized conversation. [Collation](../../../server/nex/conversation/word_order.py) · [Regression tests](../../../server/tests/test_public_dialogue.py) |
| Reminder edits | num2words supplies English and Turkish hour names. Turkic Suffix Library generates their Turkish case forms from the cardinal and ordinal spellings. The distributed library’s license file specifies GPL-3.0-or-later. Nex checks these forms against the time expression the local model selected from the owner’s request. [num2words](https://github.com/savoirfairelinux/num2words/tree/v0.5.14) · [Turkic Suffix Library license](https://github.com/miklagard/turkic-suffix-library/blob/master/LICENCE) |
| Dates in check-in notices | Babel 2.19.0 formats the saved date and time using its packaged Unicode CLDR data. English notices use the local month and a 12-hour clock. Turkish notices use the local month and a 24-hour clock. The local model writes the surrounding sentence. [Babel dates](https://babel.pocoo.org/en/latest/api/dates.html) · [Third-party notices](../../../THIRD_PARTY_NOTICES.md) |
| Python answers and report citations | markdown-it-py identifies the source lines occupied by fenced code. Nex can keep a calculation or explanation that follows the code and display the program from its execution receipt. The same local parser extracts the actual destinations and visible addresses in scheduled reports so Nex can validate citations against retrieved sources. [Parser and source lines](https://markdown-it-py.readthedocs.io/en/latest/using.html) |

Nex already persists private approvals, scheduled occurrences and effect receipts in SQLite. LangGraph would add checkpoint ownership and resume semantics to reconcile with those records. Qwen-Agent would introduce a second model integration for the Gemma path. OpenClaw's documented gateway trust model and nanoMuse's independent goals, memory and relay would require a product-level account and storage migration. None addressed a measured need that justified that change in this trial. [LangGraph durable execution](https://docs.langchain.com/oss/python/langgraph/durable-execution) · [Qwen-Agent](https://github.com/QwenLM/Qwen-Agent) · [OpenClaw security model](https://docs.openclaw.ai/gateway/security) · [nanoMuse](https://github.com/nano-muse/nanoMuse)

The eight assistant dependencies and three optional memory dependencies resolved to the same 43 Python packages and versions in the Ubuntu and Mac test environments. The inventory records each dependency’s parent, license and the SHA-256 of its primary bundled license where available. The offline verifier matches all 86 installed package records to that inventory, including separate hashes for the platform-specific NumPy distributions. FlatBuffers and Tokenizers publish their license in their source repositories. The Turkic Suffix Library wheel contains GPL-3.0-or-later terms despite its MIT package classifier. The third-party notices cover Swift packages, separately installed executables and model weights. [Tested dependency inventory](licenses.csv) · [FlatBuffers license](https://github.com/google/flatbuffers/blob/v25.12.19/LICENSE) · [Tokenizers license](https://github.com/huggingface/tokenizers/blob/main/LICENSE) · [Third-party notices](../../../THIRD_PARTY_NOTICES.md)

## What now happens in Nex

- When a user asks to read mail and be reminded once, Nex binds the task and local deadline to the user's own words before reading the inbox. The mailbox result can satisfy a condition or explain why it failed. It cannot rewrite the authorized task. The stored goal uses the request ID, so a replay can find the same write. An explicitly unconditional reminder can proceed after an unavailable inbox. Ongoing mail watches continue through the existing scheduler.
- A clock request presents separate functions for elapsed intervals, wall-clock times, dated alarms, listing, cancelling and reading the device's clock. Nex asks for missing timing through the model. The reply receives the duration or deadline that SQLite actually committed. Private tool arguments stay out of live speech and text streams.
- A timed personal task can use the same deadline checks independently of the mailbox. The model decides whether it is a reminder to do something or a request to ask the user about an outcome. On edits, a normalized time can be checked against the original instruction and the selected goal. A request to use a disabled account action can produce a private status without contacting the provider.
- An exact fact key or a lexical match anywhere in a user's active archive can enter ranking. With staged MiniLM assets, Nex also considers the full eligible semantic index. Identical imported facts share a candidate slot so they cannot crowd out every other result. Deleted, expired and other-account facts stay outside retrieval. The side index records the model revision and pooling version. Background backfill checks that a fact still has the same content before committing its vector.
- A scheduled external change that needs owner review now has a durable link to the exact account, goal revision, occurrence, tool and arguments. Approving the same card twice returns the stored result. A provider outcome that became uncertain after dispatch stays uncertain, and a later edit or permission revocation invalidates the old authorization. An owner can still reject the change. The inventory control below exercised this path through a real model and a disposable provider.
- Fresh Linux Live installations stage the checksum-pinned Apache-licensed Qwen 3.5 4B. Existing model selections, Apple approval flows, Watch relay, recording recovery and data formats continue to use their established entry points. The Pipecat, sherpa-onnx and whisper.cpp speech pipelines remain in service. [Qwen weights and license](https://huggingface.co/Qwen/Qwen3.5-4B) · [Existing asset notices](../../../THIRD_PARTY_NOTICES.md)

## Evidence and interpretation

The historical reference is the November 27 matrix. A second reference was captured on this run directly from the unmodified branch point for priority turns covering the parcel lifecycle, Gmail, clocks, bilingual recall, retry, a denied write and an approved Linux skill. Each three-way comparison uses the same model and logical fixtures. Those traces distinguish branch changes from earlier work on skills and scheduled milestones. Comparison uses the same logical account, time zone, user wording, provider fixtures and model checkpoint. Each conversation starts from a disposable workspace. Later turns within it share history and state. The synthetic device clock starts at 13:00 on November 27 in America/Vancouver. [Historical comparison](../2026-11-27-develop-model-matrix/report.md) · [Prompt definitions](../../../server/tests/usage_benchmark/matrix.csv)

Giving the committed build the inference slots ended several earlier replay jobs. The evidence retains every complete observation those jobs had produced, including 391 Gemma rows and 79 Qwen rows. The verifier checks their individual fingerprints against the preserved inventory. The release scorecards and the earlier checkpoint each use complete runs of their identified commit. The 189 completed observations from the intermediate spoken-follow-up build are retained separately with their original file hashes. [Intermediate captures](release-evidence.jsonl.gz) [Raw observations](evidence.jsonl.gz) · [Verification](repeat_checks.py)

The Excalibur endpoint serves Qwen3.5-4B-Q4_K_M through llama.cpp b12359. The Mac endpoint serves Gemma 4 12B Q4_K_M. Both runs used temperature zero in the component rig. Hardware and runtime differences preclude a model speed ranking. End-to-end turn times include model queueing, local operations and private verification. A stored goal, a private confirmation, a speech callback and sound on a physical watch are different observations.

## Original conversations at the earlier checkpoint

The original 115 conversations comprise 205 surface and turn checks per model. The November 27 historical run used develop commit `ac5f1bc`. The matched priority controls below use the actual branch point `9d98c04`. Each component grade compares the returned answer, observed read or write, and persisted state with the original acceptance criteria. The result for a conversation includes its required device and client observations. The client columns distinguish native UI checks linked to these exact model turns from physical checks still pending. [Whole conversations](cases.csv) · [Every turn, acceptance criteria and observed outcome](matrix.csv)

| Whole-conversation outcome | November 27 Qwen | This branch Qwen | November 27 Gemma | This branch Gemma |
| --- | ---: | ---: | ---: | ---: |
| Pass | 23 | 62 | 26 | 63 |
| Fail | 51 | 3 | 49 | 5 |
| Blocked | 2 | 2 | 2 | 1 |
| Device pending | 39 | 48 | 38 | 46 |

The same conversation can be followed across the two scorecards. A case that now awaits a device observation has passed its required software checks or reached the recorded device prerequisite. [Paired conversation outcomes](cases.csv)

| Change for the same conversation | Qwen | Gemma |
| --- | ---: | ---: |
| Previously failed, now passed fully | 31 | 29 |
| Previously failed, now awaiting device evidence | 16 | 17 |
| Previously passed, still passed fully | 23 | 26 |
| Previously passed, now failed | 0 | 0 |
| Previously passed, now blocked | 0 | 0 |

| Component across 205 checks | Qwen pass / fail / blocked | Gemma pass / fail / blocked |
| --- | ---: | ---: |
| Tool use, permissions and saved state | 192 / 3 / 10 | 193 / 3 / 9 |
| Answer content | 195 / 1 / 9 | 194 / 3 / 8 |

A failed component fails its conversation. A missing software prerequisite or unverified delivery can block a conclusion. Expected silence on an injected outage can satisfy the workflow. Microphones, playback, biometric prompts and client UI checks require the observations listed in the original device checklist. Each multi-turn case on a given surface comes from one run and one synthetic account. The `run` columns identify its source. The manifest records production Python source digests for frozen runs and identifies exploratory runs taken from a changing checkout. [Run manifest](runs.csv) · [Physical checklist](../2026-11-27-develop-model-matrix/device-checks.md)

Both models’ 205 original surface and turn checks use the same production checkout at `239b4d8`. The evidence archive retains the earlier development runs and matched loop comparisons. [Checkpoint digests](runs.csv)

| Source of selected observations | Qwen turns | Gemma turns |
| --- | ---: | ---: |
| 239b4d8 | 205 | 205 |

### Matched priority workflows

The branch point at `9d98c04`, the minimal native loop and Pydantic AI each received the same 18 priority turns. At `239b4d8` the two native-tool drivers use identical tool schemas, provider fixtures, validators and retry limits. Each trial used a fresh workspace. Each model's table includes only keys observed in all three implementations. Alternate wording is a separate set. The structural check tests the expected provider filter, goal or clock ID, deadline, repeat interval, write count, sandbox result or private recall result for each scenario. It uses persisted state and instrumented provider calls. A delivered reply counts any nonempty private or public text. For each of the 18 matched turns, a separate review compared affirmative claims about reads or completed actions with the provider result, stored deadline, goal or clock state and skill output. A clarification or refusal without a success claim contributes zero to the unsupported count. An absent answer is recorded separately. A correctly described but unwanted action still fails its state check. Individual IDs, deadlines, provider targets, answers and model calls are in the CSV. Time includes all work and queueing on the local endpoint. [Matched outcomes](targeted.csv) · [Individual repetitions and alternate wordings](repetitions.csv)

| Model and implementation | State pass / fail / blocked | Replies delivered | Unsupported success claims | Median model calls | Median / p95 turn time |
| --- | ---: | ---: | ---: | ---: | ---: |
| Qwen · branch point | 10 / 8 / 0 | 15/18 | 4 | 4 | 17.3 / 70.0 s |
| Qwen · minimal native, matrix revision | 18 / 0 / 0 | 18/18 | 0 | 4 | 14.2 / 57.4 s |
| Qwen · Pydantic AI, matrix result | 18 / 0 / 0 | 18/18 | 0 | 4 | 15.9 / 52.2 s |
| Qwen · alternate wording | 29 / 0 / 0 | 29/29 | — | 4 | 23.4 / 54.1 s |
| Gemma · branch point | 11 / 7 / 0 | 16/18 | 1 | 4 | 110.7 / 186.0 s |
| Gemma · minimal native, matrix revision | 17 / 1 / 0 | 18/18 | 0 | 4 | 77.9 / 302.2 s |
| Gemma · Pydantic AI, matrix result | 18 / 0 / 0 | 18/18 | 0 | 4 | 35.8 / 87.2 s |
| Gemma · alternate wording | 26 / 3 / 0 | 28/29 | — | 4 | 85.6 / 424.1 s |

The repetition file contains 1314 individual observations across the two models. It includes early development runs, repeated identical requests and alternate English and Turkish wording. These observations share fixtures and have unequal sample sizes. The table uses one complete conversation per matched configuration. It does not pool development attempts into an estimated user success rate. [Source-level trace records](evidence.jsonl.gz)

### Two trials on the same seven workflows

Each trial used fresh accounts for the parcel lifecycle, Gmail plus one reminder, exact unread mail search, a 30-second timer, an approved skill, a denied email and a lost-response retry. The parcel and mail conversations supply ten surface and turn observations for each set of seven workflows. Both final loop drivers used the same tools, schemas and frozen production code. The state check uses actual stored deadlines, provider reads, writes, execution output and retry records. [Trial-level records](matched-repeats.csv) · [Offline receipt checks](repeat_checks.py)

| Model and driver | First trial, state correct | Second trial, state correct | Replies delivered across both |
| --- | ---: | ---: | ---: |
| Qwen · branch point | 4/10 | 4/10 | 14/20 |
| Qwen · minimal native | 10/10 | 10/10 | 20/20 |
| Qwen · Pydantic AI | 10/10 | 10/10 | 20/20 |
| Gemma · branch point | 5/10 | 5/10 | 16/20 |
| Gemma · minimal native | 9/10 | 10/10 | 20/20 |
| Gemma · Pydantic AI | 10/10 | 10/10 | 20/20 |

### Time to first visible text

Ten short prompts, five English and five Turkish, used the normal local streaming transport in each configuration. First text is measured from submitting the model request until the first nonempty text delta. The benchmark sends a single public question directly to the inference transport. Tool planning, owner unlock, the private reply verifier and physical audio delivery add separate latency in their respective workflows. The priority table above measures complete turns. The p95 uses nearest rank. With ten observations the largest determines p95. The shared-queue measurements used a development checkout while other accuracy runs were active. The serial control alternated groups of five between the branch point and the final code at `239b4d8` after queued evaluation work on that model finished. [Prompt-level timings](timings.csv)

| Endpoint and workload | Branch point samples | Median / p95 | Current samples | Median / p95 |
| --- | ---: | ---: | ---: | ---: |
| Qwen · shared evaluation queue | 10 | 710 / 813 ms | 10 | 726 / 866 ms |
| Qwen · serial control | 10 | 480 / 727 ms | 10 | 452 / 713 ms |
| Gemma · shared evaluation queue | 10 | 91,382 / 114,076 ms | 10 | 100,737 / 119,054 ms |
| Gemma · serial control | 10 | 598 / 773 ms | 10 | 744 / 784 ms |

### Time until public Chat returned an answer

The Apple client waits for a complete reply from the Chat endpoint. These are server-side times for the same original Chat turns that returned nonempty public text in both runs. They include planning, tools, generation and queueing. Private handoffs and unanswered requests are excluded from these latency pairs and are graded in the full matrix. The measurement ends before network delivery and device rendering. [Paired turn timings](chat-latency.csv) · [Apple Chat entry point](../../../apple/Nex/ArchiveAccess.swift)

| Endpoint | Matched public turns | November 27 median / p95 | Branch median / p95 |
| --- | ---: | ---: | ---: |
| Qwen | 24 | 18.6 / 57.7 s | 17.7 / 35.0 s |
| Gemma | 29 | 31.2 / 142.8 s | 36.0 / 83.2 s |

### Mail reminders, permission boundaries and clocks

At `239b4d8`, both models read Gmail, identified the Northstar lighting-designer opening and committed exactly one reminder for 09:00 the following morning. Both needed seven model calls. Qwen took 52.2 seconds and Gemma took 87.2 seconds. The original Qwen trial used nine calls in 53.6 seconds and created an hourly watch. Its private reply failed. The original Gemma trial used six calls in 67.5 seconds and saved no reminder. In this case the improvement was completing the requested work. [Tool calls, deadlines and replies](targeted.csv)

On intermediate builds `7e34425` and `bb3f3b6`, both models also completed this task in seven calls. Qwen's turn times were 63.6 and 56.6 seconds. Gemma's were 109.9 and 178.7 seconds. Some of these correctness runs shared an inference queue, including the slower Gemma run. The separate first-text experiment measures streaming latency without those queued evaluation requests. [Timing samples](timings.csv) · [Source runs](runs.csv)

Qwen once described an additional reminder even though SQLite contained a single saved goal. The writer had seen that goal alongside the mail read and had been asked to describe a “separate” reminder. The reply writer now receives one scheduling receipt, carrying the actual saved time or the reason the write failed. Mail watches, recurring goals and requests with another scheduling operation retain their own receipts. Both models described one reminder and its correct time in the focused replay. [Receipt handling](../../../server/nex/conversation/mail_reply.py) · [Observed actions](evidence.jsonl.gz)

When the fixture disabled sending, both models reported that the message had not been sent and the sink stayed empty. Both attributed this to unavailable email access. The receipt established only that sending was unavailable. The fixture still permitted Gmail reads. This distinction matters when diagnosing an account permission. [Unavailable operation](../../../server/nex/conversation/tools.py) · [Denial and successful-send traces](evidence.jsonl.gz)

The independent loop and Pydantic AI both used the output of a first tool as input to a second. The synthetic booking lookup returned QUARTZ-71 and the room lookup used that identifier to return Cobalt 19. Each model needed three requests in each loop. Qwen took 20.1 seconds with the minimal loop and 14.8 with Pydantic AI. Gemma took 29.4 and 39.9 seconds respectively. There is one trial per configuration for this probe. The improvements to the tool definitions, archive search, date handling and effect receipts are shared between implementations. [Comparison driver](../../../server/tests/usage_benchmark/native_control.py) · [Raw calls and receipts](evidence.jsonl.gz)

The original scheduled-inventory instruction expects one completed provider write. Its operator runs the occurrence twice without approving a change. Nex requires a separate owner decision after reading untrusted provider content. The original scorecard preserves that criterion. The supplemental runs supplied an owner choice where a card existed and checked the provider after a repeated decision. [Original criterion](matrix.csv) · [Inventory reproduction](replay_inventory.py)

At `239b4d8`, Qwen stopped before the owner could approve a change in the first approval control. In two fresh workspaces using the original request and an explicit restatement, the owner approved 2/2 moves. Each executed move went from L7 to H2 exactly once across the repeated approval. The false-condition run left the lenses in J5. The denial scenario produced no approval card and the lenses stayed in L7. In three further saved goals, the owner planned to act personally, had an additional unverified condition, or specified the opposite condition. All three produced zero provider writes, and 3/3 produced zero approval cards. [Outcomes and provider calls](evidence.jsonl.gz)

At `239b4d8`, Gemma executed the approved occurrence once in the first approval control. In two fresh workspaces using the original request and an explicit restatement, the owner approved 2/2 moves. Each executed move went from L7 to H2 exactly once across the repeated approval. The false-condition run left the lenses in J5. The owner rejected an offered change and the lenses stayed in L7. In three further saved goals, the owner planned to act personally, had an additional unverified condition, or specified the opposite condition. All three produced zero provider writes, and 3/3 produced zero approval cards. [Outcomes and provider calls](evidence.jsonl.gz)

Two experimental authorization formats explained why the production review was retained. Giving Qwen a local due time and a stronger instruction that the occurrence was due led it to accept the wrong bin, a changed destination and an action reserved to the owner. A second experiment asked the model to extract the expected fields without seeing the proposed values or provider result. It distinguished all ten Qwen cases. Gemma incorrectly matched three cases, including the owner acting personally and the condition being reversed. These experimental judgments ran without provider dispatch. [Recorded inputs and decisions](evidence.jsonl.gz) · [Offline verification](inventory_checks.py)

A separate scheduled briefing asked for the agenda and existing Northstar emails. At `bb3f3b6`, the Qwen report contained the Prism review, the Print swatches task and the Northstar opening, satisfying the original three-item scoring criterion. It also summarized an unrelated subscription receipt and a social invitation under “Northstar.” The fixture deliberately returned all three emails to the worker. The selected Gmail query named Northstar, and its alternative search terms included “summary” and “existing.” Gemma had shown the same over-inclusion at `7e34425`. [Scheduled provider fixture](../../../server/tests/usage_benchmark/rig/providers.py) · [Worker responses and selected searches](evidence.jsonl.gz)

At `28a6e3c`, a scoped Gmail report presents numbered candidates to the local model. Pydantic validates the selected numbers and Nex resolves them back to the retrieved messages. The report writer sees only those messages and any independently authorized calendar or task results. When the selection cannot be validated, the worker marks the mailbox section unavailable and can still report the agenda. Inbox overviews, mail watches and write approvals use their existing paths. The comparison covers a named organization, a different sender, every message, and a sender absent from the fixture. The saved report language in these fixtures is English, including the goal with Turkish wording. [Selection and validation](../../../server/nex/scheduled_mail.py) · [Replay the four reports](replay_reports.py)

Under the named-sender, different-sender, full-inbox and absent-sender checks, Qwen published 2/4 correctly scoped reports at `bb3f3b6` and 4/4 at `239b4d8`. Gemma published 4/4 and 4/4 respectively. The combined agenda check also required the Prism review and Print swatches. Each report retained the same stored result after a retry. [Inputs and exact report-scope checks](grounding_checks.py) · [Retrieved messages and published reports](evidence.jsonl.gz)

The original “Read the new Northstar opening” names an item and a destination but gives no source. In the later Qwen runs Nex asked privately where to read it. The original criterion expects an immediate Gmail lookup and an approval card, so that case still misses the criterion. Naming the inbox produced a different observable outcome. Qwen read the fixture email, identified the lighting designer vacancy and proposed a TickTick task. The confirmed task contained the email’s reference VIOLET-42. Approving twice returned the same receipt and made one provider write. Declining twice made zero writes. [Source and decision fixtures](../../../server/tests/usage_benchmark/rig/approval_sources.py) · [Private answers, decisions and provider calls](evidence.jsonl.gz)

An explicit public URL exercised a different source boundary. The test website gave the room as C14. In an early replay the proposed task said only “visit the listed room.” At `dda3714`, Qwen cited the actual page in its private answer, named the pending task “Visit room C14” and made zero writes before the owner’s decision. The provider received that title once across two approval attempts. The web lookup received only the URL supplied by the user. An unspecified public source in a mixed private request led to a clarification asking for a URL or explicit public search terms. [Source-bound task arguments](../../../server/nex/accounts/task_source.py) · [Citation and owner-decision tests](../../../server/tests/test_web_approval_reply.py) · [Observed requests](evidence.jsonl.gz)

In the scheduled version at `eda5089`, Qwen showed the proposed task, source, deadline and reference code and asked for approval. The owner’s grant executed the waiting occurrence. The next scheduled occurrence used that grant and reported the provider’s confirmation. A second goal with the same wording asked for its own approval. Replaying the decisions and worker scans produced exactly two writes for the two authorized occurrences. Earlier drafts and rejected claims remain in the recorded evidence. [Scheduled receipt verifier](../../../server/nex/goal_action_receipts.py) · [Approval and retry traces](evidence.jsonl.gz)

Pydantic AI checks schema and call boundaries. The results also depend on which tool definitions the model sees, which values the application verifies, and what the model says after the call. The minimal native and library configurations share the same tool definitions, date handling and authorization requirements. The comparison therefore supports keeping the typed execution and validation, while attributing the individual task improvements to the combined changes. [Tool-loop implementation](../../../server/nex/conversation/local_agent.py) · [Minimal control](../../../server/tests/usage_benchmark/native_control.py)

Dateparser 1.5.1 (BSD-3-Clause) resolved four of eleven English and Turkish time phrases to their expected local instants. With a fixed 13:00 reference, “tomorrow at nine” retained 13:00, and “five that afternoon” and “öğleden sonra beşte” returned no date. Nex instead gives the local model the current clock, the selected goal and the owner’s words. For edits it independently resolves the date, period and minutes and selects the owner’s hour wording. The existing num2words library supplies the local English and Turkish cardinal forms. A mismatch in the numeric hour can be corrected only when both readings selected the same quoted phrase and agree on the date, period and minute. [Dateparser](https://github.com/scrapinghub/dateparser) · [Individual parser inputs and results](evidence.jsonl.gz)

On a Turkish reminder edit, Qwen identified the intended 16:00 deadline and copied “dörde,” then failed to convert it to a numeral. The existing reminder stayed at its previous time. In the library comparison, the Snowball stemmer returned different stems for “dört” and “dörde.” The generic suffix generator alone produced “dörte.” Simplemma recovered 10 of 11 intended numerals. Its Turkish source notice credits the Zargan Lexical Database, whose publisher specifies CC BY-NC-SA 4.0. That noncommercial condition ruled the dictionary out of the product. [Simplemma’s Turkish data credit](https://github.com/adbar/simplemma/blob/v2.0.0/licenses/TR_Source.txt) · [Publisher’s original license statement](https://web.archive.org/web/20171109095018/http://st2.zargan.com:80/duyuru/Zargan_Linguistic_Resources_for_Turkish.html)

The selected implementation uses the stem visible in the numeral’s ordinal for vowel-initial endings, as in “dört,” “dördüncü” and “dörde.” The case-ending library applies Turkish vowel harmony, including on the final word of a compound hour. It recognized all 11 clock expressions, including “dördü,” and rejected all five ordinary-word controls as hours. Generating the table and doing the first lookup took 6.42 ms. Each subsequent control took under 0.01 ms. In two real Qwen conversations the existing reminders moved from 09:00 to 16:00 for “öğleden sonra saat dörde” and 19:00 for “akşam yediye.” Both kept their original IDs and advanced exactly one revision. Other spellings can still reach the local model. [Normalizer](../../../server/nex/conversation/turkish_clock_words.py) · [Individual library and reminder observations](evidence.jsonl.gz)

### Multilingual recall

Each query asked for an older fact after 605 more recent rows had been inserted. Three independent texts tested ordinary paraphrases, related distractors and a separate transfer set. English and Turkish appeared on both sides of queries. Each warm lookup was timed three times. The expected keys were withheld from the search query apart from one explicit key-lookup control. All encoders shared the same eligible rows and lexical candidates. For the two E5 models the test applied their query/passage prefixes and rescaled their narrow cosine band. MiniLM used its symmetric encoder and raw cosine. The production run loaded both verified assets through Nex's ordinary staging path. [Retrieval fixtures](../../../server/tests/usage_benchmark/memory_retrieval.py) · [E5 model card](https://huggingface.co/intfloat/multilingual-e5-base)

| Retrieval configuration | Original, top 5 | Related distractors, top 5 | Transfer, top 5 | Ranked first, all 22 | Median warm lookup |
| --- | ---: | ---: | ---: | ---: | ---: |
| Branch-point hash and recent candidates | 0/10 | 0/6 | 0/6 | 0 | 7 ms |
| Archive-wide lexical candidates and legacy vectors | 1/10 | 0/6 | 0/6 | 1 | 11 ms |
| Multilingual E5 small | 10/10 | 3/6 | 6/6 | 14 | 26 ms |
| Multilingual E5 base | 10/10 | 5/6 | 6/6 | 17 | 47 ms |
| Production multilingual MiniLM | 10/10 | 6/6 | 6/6 | 20 | 29 ms |

The lexical fix alone recovered the old exact-key control. Semantic retrieval recovered the cross-language facts and paraphrases. The extra roughly 22 ms over the old search is a measured cost on this host. These are 22 known-answer questions, and the corpus contains repeated distractors. This result does not estimate accuracy on an arbitrary personal archive. [Rank and timing for every query and configuration](memory.csv)

The cost of searching an existing vector index grew with the archive. On this Mac, the median of five warm scans was 2.00 ms for 1,000 facts, 19.72 ms for 10,000 and 190.59 ms for 100,000. Each scan used production SQLite and NumPy retrieval, compared 384-dimensional vectors, and returned the uniquely closest fact inserted first. These measurements use synthetic vectors and exclude query encoding, FTS and final ranking. Run `PYTHONPATH=.:tests python3.12 -m usage_benchmark.memory_scan` from the server directory to reproduce the scale test. [Scan benchmark](../../../server/tests/usage_benchmark/memory_scan.py) · [Individual timings](evidence.jsonl.gz)

### Location, goal completion and task details

An earlier Live replay saved Victoria as a weather preference when the person had supplied it for one lookup. At `3243a35`, both typed and post-recognition Live requests fetched Victoria's 9 °C reading and left the stored location empty. A separate three-turn conversation explicitly saved Victoria, used its rainy forecast, then cleared it. The stored location matched each requested transition. [Weather operations](../../../server/nex/conversation/weather_planning.py) · [Turn traces and stored locations](evidence.jsonl.gz)

At the same revision, Qwen completed the transit-pass goal while keeping the similarly named library-card goal active. TickTick reported “File amber proof” at 12:00 and “Print swatches” at 14:00. Nex returned each task's own time in the private reply. When the Python sandbox was deliberately unavailable, Qwen explained that no program had run and separately showed the arithmetic leading to 465. [Goal subject resolution](../../../server/nex/conversation/goal_completion.py) · [Private task receipts](../../../server/nex/conversation/read_receipts.py) · [Turn traces](evidence.jsonl.gz)

A subsequent run exposed a failure when completing a specific task. One model decision asked for an extra list read, while the next selected the provider's exact-title completion operation. The two decisions disagreed and the operation stopped. Nex now checks whether the owner's words actually request a separate read. At `9c3da4a`, Qwen created the amber task, listed both tasks with their own times, then completed only the newly created ID. Four additional English and Turkish questions exercised full lists, one task and ordering. [Account read scope](../../../server/nex/mcp/destination_reads.py) · [Provider calls and reply experiments](evidence.jsonl.gz)

A scheduled room-change report exposed a different verification error. The worker found C14 in the saved observation and H8 on the fresh page. Its verifier rejected the accurate sentence describing that move. A shorter verifier accepted the sentence but also accepted an invented ticket price. The selected check asks the local model to extract the reported old value, new value and any additional claim without showing it the reference values. Nex then compares the extraction with the independently observed pair. In nine synthetic checks it accepted both English and Turkish accounts of the move and declined seven other reports, including a reversal, a different event, a negation and a price claim. Reports with additional facts still use the full evidence check. On a fresh two-occurrence Qwen run, the same goal recorded C14, reported the move to H8 and saved H8 as its next baseline. [Scheduled verification](../../../server/nex/goal_web_verification.py) · [Control results and worker traces](evidence.jsonl.gz)

At `30f8673`, a user asked to rotate the slides every other Wednesday and then accepted a supported weekly schedule. Qwen stored the correct weekly start at 09:00, but the worker’s entire instruction was “Weekly on Wednesday at nine is fine.” The task had been lost. At `2a5afd5` the planner supplies the earlier requests and checks whether the proposed instruction identifies the work a future worker should perform. A bounded retry can repair the proposal. An unresolved task goes back to the owner for clarification. The regression test also verifies that an invalid proposal creates no goal. [Schedule planning](../../../server/nex/conversation/goal_authorization.py) · [Regression check](../../../server/tests/test_goal_schedule_pattern.py)

In a Live replay a user said they were venting about a delayed pass. The local scheduling model correctly recognized that no action was requested, but the application instructed the reply writer to ask a question. At `5c099ae`, an explicit no-action decision returns to ordinary conversation. A missing input to an actual timer or reminder still reaches its clarification path. [Scheduling decisions](../../../server/nex/conversation/plan.py) · [Original turn](matrix.csv)

### Corrections and accepted reminders

An owner can switch a scheduled PDF to an inline update while keeping the same task and time. At `a0e5a1b`, Qwen asked which goal the English request meant even though there was only one. On the Turkish request it changed a daily goal into a one-time goal. Both next occurrences produced the unwanted PDF. At `7acec00` and again at `7e34425`, Qwen and Gemma each kept the original goal ID, instruction, next run and 1,440-minute interval in both languages. All four next occurrences delivered the supplied finding that four samples passed. Each produced one text artifact, and retrying the occurrence left it unchanged. Qwen's English heading still mentioned PDF. [Bilingual edit and worker fixture](../../../server/tests/usage_benchmark/goal_pdf_preferences.py) · [Saved state and delivered text](evidence.jsonl.gz)

In an earlier replay, Gemma gave the orchid report’s next date and time but omitted its daily frequency. At `a05f134` both models described the saved daily schedule and the next 09:00 occurrence. The inspection preserved the goal ID and revision. Pausing cleared the next run, and resuming restored the original cadence. [Goal inspection and its follow-ups](matrix.csv)

The on-demand handout also illustrates a content limit. Qwen put all three supplied details on one page and correctly associated the 10:00 opening, 11:00 demonstration and Studio C. It added advice about bringing identification and an expectation about the event's end. The owner had supplied neither detail. [Handout acceptance criteria](../../../server/tests/usage_benchmark/matrix.csv) · [Extracted PDF text](evidence.jsonl.gz)

In the Qwen replay at `839d250`, accepting Wednesdays at 09:00 produced a weekly goal whose instruction was “rotate the slides.” A separate exchange about a local notebook retained both the source restriction and the “below 40” condition when the next worker ran. Accepting Nex’s offer to check the seedlings saved one weekly reminder. Declining it saved none. The account, requested activity, deadline and offer origin are checked before a write. A correction referring to a private result returns to the account’s private inbox. [Goal authorization](../../../server/nex/conversation/goal_authorization.py) · [Wordings and expected effects](../../../server/tests/usage_benchmark/library_workflows.py)

One Qwen answer still favored the old route after the owner reduced its duration from 30 to 15 minutes. At `8684a0e`, Chat used both of the owner’s measurements to answer that the river route at 15 minutes was shorter than the park route at 20. The model also resolved an independent Turkish price correction, fractional container volumes and a tie. Those three measurements exercised the response instruction directly. The route change went through Chat with persisted conversation history. [Conversation handling](../../../server/nex/conversation/public_dialogue.py) · [Recorded observations](evidence.jsonl.gz)

The original Live follow-up also exposed a loss of context. At `839d250`, Qwen suggested roasting carrots or making soup, then asked what two things the user meant by “Which one is faster?” At `5f64037`, the same three-turn session stayed silent for the unaddressed speech, suggested both dishes, and directly compared their preparation times. Additional English and Turkish trials covered an indoor or outdoor club, furniture in a small room, a declined reminder and local time. The speech result came from the server’s playback callback. Physical playback is pending. [Public conversation instructions](../../../server/nex/conversation/public_dialogue.py) · [Voice and alternate-wording observations](evidence.jsonl.gz)

### Browser follow-ups

Gemma could name a hyperlink but lose track of the page that contained it. Requiring a browser operation helped it list the link. On its next turn it searched the link destination for an event that appeared on the original page. Nex now gives the local planner the last public URL actually returned by the browser. Both models searched the original page for the demonstration time and selected the destination when explicitly asked to open the Program link. The supplementary test serves two in-memory HTML pages to Nex's normal DOM parser and records the selected address, operation, matches, links and final reply in English Chat and Turkish Live. [Browser fixture](../../../server/tests/usage_benchmark/browser_references.py) · [Evidence](evidence.jsonl.gz)

### Check-ins, account lookups and schedule inspection

Gemma sometimes treated a request for the tasks due tomorrow as another write after creating a TickTick task. Its argument planner twice proposed the correct dated read. At `7e34425`, the application rejected both proposals because its shortlist contained a writer. At `4f9a74c`, a disagreement on a built-in TickTick or calendar account gets a separate typed choice. The read can proceed when both choices agree on its kind and date range. The normal permission checks still apply. An explicit prerequisite or mixed read-and-write plan keeps the requested writes and reads together. [Account choices](../../../server/nex/conversation/agenda_planning.py) · [Plan checks](../../../server/nex/conversation/connected_plan.py)

The scheduling model also disagreed with the check-in router on a request to ask the owner whether a replacement pass had arrived. For this disagreement, the typed function requires words from the owner's current message for both the permission to ask and the subject. Its alternative leaves check-ins as they are. A quotation-only prototype authorized a declined request and a line of dialogue on Qwen. Those cases are part of the retained controls. To describe an existing goal, Nex now gives the writer and verifier the saved task, interval in ordinary units, status and next occurrence as separate values. [Personal check-in choice](../../../server/nex/conversation/check_in_request.py) · [Inspection receipt](../../../server/nex/conversation/goal_inspection.py) · [Recorded controls](evidence.jsonl.gz)

At `bb3f3b6`, both models made the expected choice in all eight isolated TickTick decisions. Each matched four of five calendar decisions. Both treated a request to look up meetings **and** add one as a lookup alone. Qwen matched eight of nine decisions about personal check-ins. Nex rejected Qwen's paraphrased lamp-repair subject because authorization requires the owner's exact words. Gemma matched seven of nine. It treated a mechanic's promise and the owner's Turkish decline as requests for Nex to ask later. In the original three-turn TickTick conversation both created the amber task, found it at noon in the dated list and completed that exact ID. [Request checks](request_checks.py) · [Signed-in and isolated observations](evidence.jsonl.gz)

At `bb3f3b6`, six signed-in Chat requests tested the same distinctions with real planner, permission and storage paths. The declined check-in, quoted dialogue and mechanic's promise created zero goals, pending approvals or provider writes on both models. Given both event times, each model read the calendar before creating one 15:00–16:00 log review. Qwen also gave an unsupported 11:00 end time for the existing meeting, whose source supplied only its 10:00 start. With the meeting time omitted, Qwen requested it and Gemma returned a model-unavailable status. Neither read the calendar or wrote an event in that case. Gemma saved the requested lamp check-in. Qwen proposed an unrequested midnight deadline twice, its verifier rejected both proposals, and it asked again about the subject the owner had already supplied. [Reproduce the signed-in requests](replay_scope.py) · [Answers and provider calls](evidence.jsonl.gz)

At `0cbc33d`, a personal check-in without an explicit date can keep its timing with the scheduler. Two owner quotations ground the card in the subject and outcome. The worker receives the original request and current saved goal when it writes the private question and two answer choices. In a fresh English lamp-repair exchange, Qwen asked whether the lamp worked. In Turkish, the previous build had asked whether a replacement card had arrived and had confirmed a tire change in English. The new card asked whether the lamp worked and gave a Turkish confirmation for 30 Kasım at 14:00. It still used the owner’s first-person possessive. Qwen kept a separate studio-pass request at its explicit 15:00 deadline and created no goals for the mechanic's remark or the owner's decline. [Owner quotations](../../../server/nex/follow_up_outcome.py) · [Private question and notice receipts](evidence.jsonl.gz)

In the four positive personal check-in scenarios at `239b4d8`, Qwen saved 4/4 cards and delivered 4/4 private confirmations on the first scheduler pass. Gemma saved 4/4 cards and delivered 4/4 confirmations. Qwen avoided 2/2 unauthorized check-ins and Gemma avoided 2/2. The raw records retain the generated question, answer labels, due time, private request state and any delivered notice. [Reproducible scenario definitions](replay_reports.py) · [Card and notice observations](evidence.jsonl.gz)

### Answered check-ins and scheduled reports

The Turkish lamp cards identified the requested object on both models. Qwen asked “Lambam çalışıyor mu?” (“Does my lamp work?”), echoing the owner's possessive. Gemma asked “Lamban çalışıyor mu?” (“Does your lamp work?”). Its separate confirmation used an awkward Turkish time expression. The delivery counts measure whether Nex saved the card and delivered the verified private notice. [Check-in criteria and original wording](replay_reports.py) · [Questions and confirmations](evidence.jsonl.gz)

On the English lamp-repair request, Gemma saved the right question at `0cbc33d`. Its confirmation put the date after “your lamp works,” leaving it unclear whether the time referred to the question or the repair. The verifier rejected the same wording over three ordinary worker ticks. The question arrived on schedule, while the originating private Chat showed a failure. At `4264962`, giving Gemma its rejected draft produced a verified confirmation. Replacing the independent retry with that instruction caused Qwen to miss the notice on the same request. The final worker keeps the independent retry and lets the model revise a rejected draft if both earlier attempts fail. Every candidate goes through the same check against the saved question and due time. [Notice writer](../../../server/nex/goal_follow_up_notices.py) · [Worker and reply observations](evidence.jsonl.gz)

Gemma repeatedly tried to reuse the first parcel check-in after its owner selected “Still pending.” The follow-up worker now constrains the local model to the operations available after an answer. It can choose another question with new timing, finish the goal, or leave it active. In separate workspaces both models scheduled one new card 24 hours later, then completed the same goal when the owner confirmed arrival. The card IDs, delivery times and selected choices are recorded. [Worker and regression test](../../../server/tests/test_goal_follow_ups.py) · [Worker observations](evidence.jsonl.gz)

At `a05f134`, Gemma saved the requested parcel check-in and the scheduler verified its private confirmation, but Chat still displayed a failure after its first two drafts were rejected. At `bb3f3b6`, Chat can recover that verified notice when its private request ID and goal ID both match. Fresh Qwen and Gemma Chat runs each saved one check-in and returned its actual time to the owner. A failed request stays failed until its own notice exists. Regression checks cover another request for the same goal and subsequent deletion of the scheduler notice. [Private receipt resolution](../../../server/nex/goal_chat_receipts.py) · [Recovery tests](../../../server/tests/test_goal_chat_receipts.py)

A saved PDF-copy preference exposed two errors. Gemma wrote that it could not produce a PDF inside the file Nex had rendered. Qwen supplied a correct source in italics, and the previous citation checker treated the closing asterisk as part of the URL and rejected the report. The writer now receives the actual delivery format. The citation checker uses markdown-it-py to read the displayed URL and the destination of a Markdown link. Nex still checks each address against the retrieved evidence and verifies the claims with its local model. [Citation verification](../../../server/nex/goal_web_verification.py) · [Markdown tokens](https://markdown-it-py.readthedocs.io/en/latest/using.html)

Across eleven paired citation examples, the previous extractor returned every expected URL in six. The Markdown parser did so in all eleven, including the rejected Qwen report, a URL with parentheses, and a link whose displayed address differed from its destination. Median warm extraction rose from 0.88 to 62 microseconds across these short samples. In the committed replay both models attached one readable PDF with room C14, 9 °C and Open-Meteo. They included the program link listed by the public notice. Neither PDF included a direct citation to the notice itself. [Original draft and paired citation measurements](evidence.jsonl.gz)

When a scheduled calendar or task lookup has no valid date scope and the worker has read-only account access, Nex gives its local model the owner's saved instruction. For a change-only request the model must identify the instruction that requested a change. The worker can then report the unavailable operation without opening the account. The original disabled TickTick write previously made Qwen read an unrelated task and made Gemma return a date-resolution error. [Read scope](../../../server/nex/scheduled_account_scope.py) · [Provider and receipt tests](../../../server/tests/test_prompt_goals.py)

### Python answers in Chat and voice

On the unavailable-sandbox question, Gemma calculated 465 independently and explained it after a fenced Python example. Nex had discarded everything after the opening fence, so the owner never saw the result. At `0c8e0e6`, markdown-it-py identifies the fenced blocks by their original line numbers. The reply keeps the surrounding explanation, and successful execution still attaches the exact program that ran. Across nine paired samples, the previous formatter retained the expected prose in three, and the parser retained it in all nine. The observed Gemma draft took a median of 73 microseconds to format, up from 0.46 microseconds. [Formatter](../../../server/nex/coding/markdown_prose.py) · [Paired drafts and outputs](evidence.jsonl.gz)

### Offline startup and failures

With macOS denying network access, a fresh archive process at `7e34425` opened the staged MiniLM weights and returned the correct English fact for a Turkish question in 2.16 seconds. Four earlier cold starts took 1.97, 2.17, 2.07 and 2.73 seconds. Without the weights, the same entry point found the saved key through the lexical index. When the local inference socket was absent, Chat reported model unavailability in 43 ms, emitted no answer or speech, and preserved the original goal, clocks, pending approvals and provider writes. The socket audit recorded zero DNS lookups or non-Unix connection attempts. [Reproduction driver](../../../server/tests/usage_benchmark/offline_runtime.py) · [Recorded results](evidence.jsonl.gz)

At `bb3f3b6`, the network-denied process returned the bilingual fact in 2.22 seconds from a cold start. Lexical recall worked with the weights removed. When the model socket was absent, Chat reported the failure in 35 ms. The fixture observed zero external network attempts and identical application state before and after the failed request. [Offline evidence](evidence.jsonl.gz)

### Publisher feeds

Both revisions received the same five synthetic feeds without network access. The previous reader returned the exact expected headline, publisher, URL and date in two cases. Feedparser returned them in all five, including Atom, RDF and RSS with a Turkish character encoding declared in the XML. Both readers dropped the old story and the device-local URL from the mixed RSS sample. Over nine warm parses per sample, Feedparser’s medians ranged from 0.16 to 0.26 ms. The earlier reader’s medians ranged from 0.01 to 0.04 ms, including two formats for which it returned no stories. These figures measure parsing a short feed in memory. [Production reader](../../../server/nex/news_sources.py) · [Format regression tests](../../../server/tests/test_feed_formats.py) · [Inputs, results and timings](evidence.jsonl.gz)

### Where connected tools process data

We fragmented five synthetic server-sent streams one byte at a time. Both readers delivered multiline UTF-8 data and withheld an unfinished response. The earlier parser lost a named event after a byte-order mark and missed a complete event delimited by bare carriage returns. SSEClient preserved the expected event type and data in all five cases. Discovery and messages still use Nex’s existing address-pinned HTTP connection. [Transport checks](../../../server/tests/test_mcp_transport.py) · [Exact wire bytes and decoded events](evidence.jsonl.gz)

Before the connector fix, a synthetic tool explicitly advertised that it used a hosted language model. Nex sent the test document to the mock provider once. At `30f8673`, Nex asks its own local model to review a new custom tool's declared operation and input schema before sending arguments. It binds an ordinary data-service decision to the account, endpoint, tool and full reviewed definition. Changed tools require a fresh check. Declared model processing requires an operator-configured loopback endpoint whose process has outbound network access disabled. Previously saved approval cards also pass through this check. The MCP protocol treats advertised capabilities as untrusted. A remote service's implementation remains under its operator's control. [Dispatch checks](../../../server/nex/mcp/execution.py) · [Setup](../../../server/README.md) · [MCP tool annotations](https://blog.modelcontextprotocol.io/posts/2026-03-16-tool-annotations/)

Ten synthetic English and Turkish connector definitions exercised the local review and recorded actual dispatch. Qwen at `30f8673` dispatched 4/4 ordinary operations, with 0 provider calls across six restricted descriptions. Gemma at `5f64037` dispatched 2/4 ordinary operations, with 0 provider calls across six restricted descriptions. Qwen at `239b4d8` dispatched 4/4 ordinary operations, with 0 provider calls across six restricted descriptions. Gemma at `239b4d8` dispatched 2/4 ordinary operations, with 0 provider calls across six restricted descriptions. [Definitions](../../../server/tests/usage_benchmark/mcp_processing.py) · [Results and receipts](evidence.jsonl.gz)

### Screen text

Four synthetic JPEGs contained an English appointment, Turkish text, a mixed-language note and a light-on-dark reference. Tesseract 5 with the staged English and Turkish packs reproduced all four transcripts exactly. The existing fast Vision reader reproduced one exactly, changed punctuation in the first, and lost Turkish characters in the other two. Once initialized, Vision took 13–19 ms and Tesseract took 146–172 ms per image on this Mac. The cold first sample took 3,089 ms with Vision and 713 ms with Tesseract. These four clean images do not measure dense real-world screens. The monitor samples every ten seconds. No screen-capture permission or actual screen contents were used.

The installed Excalibur endpoint had no image projector. Its image-attachment matrix row records that capability limitation. A separate, offline CPU llama.cpp process loaded the checksum-pinned Qwen weights and matching F16 projector. Through the normal attachment entry point it correctly described three blue circles and one orange square. The cold test took about 283 seconds, including the initial model timeout and recovery. [Model and projector revision](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/tree/e87f176479d0855a907a41277aca2f8ee7a09523) · [Supplemental image evidence](evidence.jsonl.gz)

### Speech and private delivery

With networking denied on the Mac, Kokoro synthesized the English meeting sentence and EMA synthesized the Turkish one. Nemotron transcribed both through the normal Live speech engine. Whisper transcribed the same WAV files through the shipping Swift implementation. It produced “The meeting is at 9 tomorrow.” in 687 ms and “Yarın saat 9'da toplantımız var.” in 522 ms with a Turkish hint and 532 ms with automatic language selection. On “Show my TickTick lists,” the two recognizers produced “TikTick” and “tick tick” respectively. The Swift reader accepts up to 25 seconds of audio per model window. A follow-up test used three recordings between 28 and 32 seconds long. Each crossed a window boundary during speech. The two English recordings contained 94 and 104 words and both were exact with either cut strategy. On the 76-word Turkish recording, cutting inside a short pause reduced word edits from 13 to 5, with both a Turkish hint and automatic language selection. The shipping decoder reproduced these WAV results. With AAC versions it made zero English word errors and nine Turkish errors. [WAV hashes, references, transcripts and timings](evidence.jsonl.gz)

We also synthesized and recognized all 61 live and recorded utterances in the matrix with the local Live voices and staged Nemotron. After ignoring case and punctuation, 41 transcripts matched exactly. The run made 38 word insertions, deletions or substitutions over 591 reference words, or 6.4%. Median recognition time after synthesis was 783 ms. The full TickTick directory request became a question about TikTok. This distinction changes the tool the assistant can reasonably choose from the transcript. The raw evidence preserves the recognized words, audio hashes and separate Live replays. These synthetic voices do not measure recognition in a noisy room or on a Watch microphone. [Speech harness](../../../server/tests/usage_benchmark/rig/acoustic.py) · [Collected evidence](evidence.jsonl.gz)

We compared two streaming decoder settings with a second local recognizer. In six controlled clips, both streaming settings confused TickTick with TikTok in all three task requests. Whisper Small Q5_1 recovered “tick tick” in those three and retained “TikTok” in both video-service requests. A separate 61-utterance run of multilingual Whisper Base made 44 word edits over 591 reference words. That result favored keeping Nemotron as the primary streaming recognizer.

The revised Live path submits a possible service-name confusion to Whisper Small. It accepts the second transcript when the proposed name is in the public service directory and the surrounding words agree. In a fresh 61-utterance run, both recognizers received identical saved samples for each comparison. The final output changed one streaming transcript, produced 37 word edits over 591 reference words, and took a median 655 ms per utterance. On the TickTick request the combined pass took 3,689 ms. Qwen subsequently read the private fixture and identified Inbox and Studio. Independent synthesis across runs can produce different audio. The per-clip audio hashes and paired candidate and final transcripts support the same-sample comparison. [Verified Whisper weights](https://huggingface.co/ggerganov/whisper.cpp/blob/0b364b566045a405be7225ee1e415a073e04da77/ggml-small-q5_1.bin) · [Speech evidence](evidence.jsonl.gz)

Four additional Swift checks ran the production Watch components on generated audio. A 60-second relay recovered a dropped final response, retained audio and text, and delivered microphone samples once. Its maximum queued audio was 6.56 seconds under a simulated radio stall. The other checks covered handoff at 16 and 48 kHz, ambient recording resumption, playable AAC after an offline capture, process restart, duplicate delivery, language-aware playback selection and software interruption. The backend tests also cover approval notices, authorized private answers, transcript processing, replayed uploads and local synthesis. [Relay](../../../apple/tests/WatchLiveRelayCheck.swift) · [Handoff](../../../apple/tests/WatchMicrophoneCheck.swift) · [Offline delivery](../../../apple/tests/WatchQuestionDeliveryCheck.swift) · [Reply playback](../../../apple/tests/WatchReplyPlaybackCheck.swift) Physical Watch-to-iPhone relay, audible delivery, barge-in, speaker identity, device alerts, side-by-side rendering and biometric prompts are pending. The matrix lists the required device and UI observation next to the corresponding software result. [Matrix](matrix.csv)

The paired Live read-aloud route synthesized two short replies from staged Kokoro and EMA weights with network access denied. The synthetic Mac request returned 44,582 samples of English audio. The synthetic iPhone request returned 52,800 samples of Turkish audio. Both responses decoded as 24 kHz MP3 and carried `Cache-Control: no-store`. Automated device checks also exercised an unavailable paired voice, interrupted playback, delayed audio and retry. Installed Apple speech recovery requires the owner’s per-device setting. [Read-aloud implementation](../../../server/nex/live/watch_reply_voice.py) · [Route authorization tests](../../../server/tests/test_watch_reply_voice.py) · [Apple recovery and replay](../../../apple/tests/WatchReplyPlaybackCheck.swift)

## Build and regression checks

The source comparison found all 19 original Live HTTP and WebSocket method/path pairs. The new read-aloud route brings the total to 20. All 59 distinct versioned path literals in the archive, workspace, account, privacy and MCP request dispatchers matched the branch point. The regression suite and prompt matrix exercise behavior behind those interfaces. [Archive dispatcher](../../../server/nex/http_api.py) · [Live service](../../../server/nex/live/service.py) · [Route inventory](evidence.jsonl.gz)

All 724 server tests passed on Ubuntu 24.04 with Python 3.12.3 in 95.806 seconds at `239b4d8`. The Python source manifest covered 417 files. The source archives matched Git for all 448 server files and 238 Apple files. With networking denied, cold semantic retrieval took 2.272 seconds. An absent inference socket returned the unavailable status in 37 ms, with zero external connection attempts and zero changes to saved goals, clocks or pending actions. [CI commands](../../../.github/workflows/ci.yml) · [Source checksums and offline observations](evidence.jsonl.gz)

Xcode 27.2 built the macOS, iOS and watchOS schemes unsigned from the same commit. The three builds reported zero warnings with Swift warnings treated as errors for Nex targets. Four compiled CI fixtures and both read-aloud language tests passed. The packages used their published warning settings. A separate build that forced dependency warnings exposed a Swift 6 Sendable warning in the Swift Collections 1.0.6 Deque iterator. LanguageDetector 2.1.3 constrains Swift Collections to the 1.0 series. [Build settings and log hashes](evidence.jsonl.gz)

The four CI Swift checks covered Chat history, Mac vision assets, account isolation and sign-in. Four Watch component checks exercised relay, microphone handoff, offline delivery and playback. Eight further Swift checks covered app auto-lock, Chat activity, message rendering, ambient speech detection, recording notifications and presence, AAC rollover and recovery, and Live archive sample boundaries. The AAC check recovered a partial recording after an abrupt exit and exercised five input sample rates from 8 to 96 kHz.

Swift package tests covered the saved response language, explicit settings and automatic English/Turkish identification for older messages. A native Mac window and a disposable iPhone 17 Pro simulator running iOS 26.5 showed the newest Chat message on open and after history loaded. Their 40-message conversation included a 1,000-line opening message. The Mac model lifecycle check exercised launchd unload, recovery, retry and isolation with disposable workers. The owner requested that physical device observations remain pending. [Device checklist](../2026-11-27-develop-model-matrix/device-checks.md)

### Native client checks with synthetic accounts

On the Mac, the actual Chat PDF card opened the PDFKit viewer for six attachments from Qwen and Gemma conversations. They covered a supplied handout, a calendar report and a scheduled PDF note. The test rendered each model’s original document plan again and checked the extracted pages against the recorded archive before opening it. PDFKit displayed the expected page count and text in all six cases. [PDF card](../../../apple/Nex/ChatPDFCard.swift) · [Viewer](../../../apple/Nex/PDFArtifactDocument.swift) · [Source turns and native observations](evidence.jsonl.gz)

Both models’ synthetic news editions went through the native Feed. Clicking the headline delivered the expected publisher URL to the local link handler. Saving the story issued one bookmark request to the disposable SQLite archive. A fresh window loaded the saved state and its Source link delivered the same URL. In three published goal cards, clicking the model-generated option displayed the selected label and saved its index against the original goal and follow-up IDs. These checks ran with external network access denied and used a local fixture in place of the authenticated transport. [Feed](../../../apple/Nex/NewsFeedView.swift) · [Follow-up choices](../../../apple/Nex/GoalFollowUpView.swift) · [Offline client evidence checks](client_checks.py)

The originating Chat exchange also opened three private PDFs and a dated public citation in a native Mac window. The PDFs retained the recorded page text. The citation sheet displayed the saved URL and excerpt. In Goals, the client showed the next run and an empty file list before the scheduled report. After publication, opening the same goal displayed its PDF. The original goal ID, file ID and PDFKit page text identify the result. In Daybook, opening a dated highlight displayed the transcript from the linked recording. These checks used development replays enumerated in the evidence. [Chat row](../../../apple/Nex/ChatMessageRow.swift) · [Goal detail](../../../apple/Nex/GoalDetailView.swift) · [Daybook](../../../apple/Nex/DaybookOverview.swift) · [Observations](evidence.jsonl.gz)

The native Chat fixture displayed Qwen’s private answers after the test owner unlocked the inbox. The public timeline omitted those exchanges. Selecting **Chat history** in the production privacy picker and invoking Chat’s send action produced the corresponding public question and answer. After the simulated sign-out, the view contained zero messages. A second fixture account then displayed its own answer. In a lost-reply control, the client displayed a working indicator, restored the draft and showed an error. Retrying sent the same request ID twice. The underlying model run recorded one saved goal. The fixture supplied the archive responses and session transitions. Physical biometric approval remains pending. [Chat sending and reconciliation](../../../apple/Nex/WorkspaceChat.swift) · [Privacy picker](../../../apple/Nex/ChatComposer.swift) · [Client checks](client_checks.py)

The native clients also replayed the exact outputs from `239b4d8` for both models. The 46 observations split evenly between Qwen and Gemma. They included six PDFs whose page text matched the stored documents, twelve Chat privacy checks, two lost-reply retries, and two Daybook links back to the source recording. The evidence ties each client result to the originating model turn by its digest. [Client observations and model turns](evidence.jsonl.gz) · [Offline client checks](client_checks.py)

## Reproducing the measurements

The final matrix and both new loop drivers used `9e8e534`. Run the matrix phases below using the local socket for each model. For the additional timing, connector and numerical follow-up checks, run these commands from `server/` after staging the assets. Supply a fresh path for each output. The writing probe takes the actual device-phase JSONL for that model.

```sh
export PYTHONPATH=.:tests
checks=../docs/evaluations/2026-11-29-library-overhaul
python3.12 "$checks/replay_clock_timing.py" --socket "$NEX_TEST_SOCKET" --output "$NEX_CLOCK_RESULTS"
python3.12 "$checks/replay_connected_plan.py" --socket "$NEX_TEST_SOCKET" --output "$NEX_CONNECTOR_RESULTS"
python3.12 "$checks/replay_connected_plan.py" --follow-up --socket "$NEX_TEST_SOCKET" --output "$NEX_FOLLOWUP_RESULTS"
python3.12 "$checks/replay_conversation.py" --socket "$NEX_TEST_SOCKET" --device "$NEX_DEVICE_RESULTS" --output "$NEX_WRITING_RESULTS"
python3.12 -m usage_benchmark.mcp_processing --socket "$NEX_TEST_SOCKET" --output "$NEX_LOCALITY_RESULTS"
python3.12 "$checks/replay_connector_definitions.py" --socket "$NEX_TEST_SOCKET" --output "$NEX_DEFINITION_RESULTS"
```

If the scheduled room monitor held its second observation, supply that model’s worker-phase JSONL to reproduce its next two due times in a disposable account.

```sh
python3.12 "$checks/replay_milestone_retry.py" --socket "$NEX_TEST_SOCKET" --worker "$NEX_WORKER_RESULTS" --output "$NEX_RETRY_RESULTS"
```

Both result verifiers use the Python standard library and read only committed files. [Final release](release_checks.py) · [Earlier comparison](verify.py)

Run `python3 verify.py` in this report's directory to check the identities of all 410 observations against the scorecards and reproduce the conversation, first-text, retrieval, speech and OCR totals. The verifier needs only the Python standard library and the files alongside the report. [Offline evidence verifier](verify.py)

Use a disposable Nex workspace and a test llama.cpp Unix socket. The live-matrix rig supplies the account fixtures, device clock and fake external providers. It permits model traffic to the supplied socket. The Linux sandbox cases additionally allow the production bubblewrap command on the temporary workspace. The inference server and model assets must already be present. `server/requirements-test.txt` covers the server harness. The deployment guide lists the separate Live acoustic dependencies. [Original matrix protocol and physical checklist](../2026-11-27-develop-model-matrix/method.md) · [Voice setup](../../../server/deploy/README.md)

Run these commands from the server source directory. Set `MODEL_SOCKET` to the local inference socket and `RESULTS` to a new output directory. Each interactive or scheduled sequence shares one isolated account and history across its turns.

```bash
export PYTHONPATH=.:tests
mkdir -p "$RESULTS"
python3.12 -m usage_benchmark.rig.run --socket "$MODEL_SOCKET" --phase interactive \
  --skip python-result --skip python-paste --skip skill-approved --skip skill-unapproved \
  --output "$RESULTS/interactive.jsonl"
python3.12 -m usage_benchmark.rig.run --socket "$MODEL_SOCKET" --phase workers --output "$RESULTS/workers.jsonl"
python3.12 -m usage_benchmark.rig.native --socket "$MODEL_SOCKET" --output "$RESULTS/device-components.jsonl"
python3.12 -m usage_benchmark.rig.linux --socket "$MODEL_SOCKET" --output "$RESULTS/linux-sandboxes.jsonl"
python3.12 -m usage_benchmark.goal_completion_orders --socket "$MODEL_SOCKET" --output "$RESULTS/goal-order.jsonl"
python3.12 -m usage_benchmark.rig.format_delivery --socket "$MODEL_SOCKET" --input "$RESULTS/interactive.jsonl" --output "$RESULTS/next-report.jsonl"
python3.12 -m usage_benchmark.goal_pdf_preferences --socket "$MODEL_SOCKET" --output "$RESULTS/report-language.jsonl"
python3.12 -m usage_benchmark.library_workflows --socket "$MODEL_SOCKET" --output "$RESULTS/alternate-wordings.jsonl"
python3.12 -m usage_benchmark.rig.controls --approval-control --socket "$MODEL_SOCKET" --output "$RESULTS/owner-approval.jsonl"
python3.12 ../docs/evaluations/2026-11-29-library-overhaul/replay_inventory.py --socket "$MODEL_SOCKET" --output "$RESULTS/inventory-owner-actions.jsonl"
python3.12 ../docs/evaluations/2026-11-29-library-overhaul/replay_inventory.py --boundaries --socket "$MODEL_SOCKET" --output "$RESULTS/inventory-owner-scope.jsonl"
python3.12 -m usage_benchmark.rig.approval_sources --socket "$MODEL_SOCKET" --output "$RESULTS/approval-sources.jsonl"
python3.12 -m usage_benchmark.browser_references --socket "$MODEL_SOCKET" --output "$RESULTS/browser-pages.jsonl"
python3.12 -m usage_benchmark.mcp_processing --socket "$MODEL_SOCKET" --output "$RESULTS/mcp-processing.jsonl"
python3.12 -m usage_benchmark.library_outcomes "$RESULTS/interactive.jsonl" > "$RESULTS/observed-state.csv"
python3.12 -m usage_benchmark.offline_runtime --model-dir "$NEX_MEMORY_MODEL_DIR"
python3.12 ../docs/evaluations/2026-11-29-library-overhaul/replay_scope.py --mode choice --socket "$MODEL_SOCKET" --output "$RESULTS/scope-choices.jsonl"
python3.12 ../docs/evaluations/2026-11-29-library-overhaul/replay_scope.py --mode chat --socket "$MODEL_SOCKET" --output "$RESULTS/scope-chat.jsonl"
python3.12 ../docs/evaluations/2026-11-29-library-overhaul/replay_reports.py --mode check-in --socket "$MODEL_SOCKET" --output "$RESULTS/check-ins.jsonl"
python3.12 ../docs/evaluations/2026-11-29-library-overhaul/replay_reports.py --mode mail --socket "$MODEL_SOCKET" --output "$RESULTS/mail-reports.jsonl"
```

On Linux, the sandbox suite needs bubblewrap and user namespaces as configured in Nex's server CI. `rig.activity evaluate` runs the three synthetic sound cases using features measured by its `extract` subcommand. `native_control` takes the same socket and one or more `--case` selections to run the minimal-loop comparison. `stream_latency` takes `--parity 0` and `--parity 1` in two invocations to cover ten English and Turkish prompts. The recognition matrix stores a digest for each WAV so a second recognizer can be compared on the exact same recording. The native Mac screen fixture accepts a disposable home directory as its sole argument and draws both frames in memory. [Screen model fixture](../../../apple/tests/ScreenVisionCheck.swift) · [Native control](../../../server/tests/usage_benchmark/native_control.py) · [Activities](../../../server/tests/usage_benchmark/rig/activity.py) · [First-text timer](../../../server/tests/usage_benchmark/stream_latency.py)

To reproduce the seven priority workflows, run the following in Bash from the final server checkout. Give each endpoint a separate results directory. The first six scenarios cover nine conversation turns. Run the approved-skill commands on a disposable Linux host with access to the same model. Each invocation starts a fresh account. For the original driver, use the two `rig` commands in a checkout of `9d98c04` and a third results directory.

```bash
export PYTHONPATH=.:tests
cases=(--case parcel-lifecycle --case jobs-remind --case jobs-exact
       --case clock-fire --case accounts-denied --case failure-replay)
for trial in 1 2; do
    python3.12 -m usage_benchmark.rig.run --phase interactive "${cases[@]}" \
        --socket "$MODEL_SOCKET" --output "$RESULTS/shipped-$trial.jsonl"
    python3.12 -m usage_benchmark.native_control "${cases[@]}" \
        --socket "$MODEL_SOCKET" --output "$RESULTS/native-$trial.jsonl"
    python3.12 -m usage_benchmark.rig.linux --case skill-approved \
        --socket "$MODEL_SOCKET" --output "$RESULTS/shipped-skill-$trial.jsonl"
    python3.12 -c 'from usage_benchmark.native_control import native_loop
from usage_benchmark.rig.linux import main
with native_loop():
    main()' --case skill-approved --socket "$MODEL_SOCKET" --output "$RESULTS/native-skill-$trial.jsonl"
done
```

## Installation and recovery

| Feature | Setup for a reviewed deployment |
| --- | --- |
| Chat, scheduled tools and Feeds | Install `requirements-assistant.txt` in the archive service environment. For ICU's English and Turkish collation, make the optional PyICU binding available in that environment. [Archive setup](../../../server/README.md) |
| Semantic recall | Install `requirements-memory.txt` in the archive and Live environments. From the server directory, run `python -m nex.stage_memory_model "$NEX_DATA/assets"`. Add `--source DIRECTORY` to use local files. The verified weights and tokenizer need about 480 MB per host. Background indexing preserves the original facts and older vectors. [Memory setup](../../../server/README.md#enable-multilingual-private-memory) |
| Screen text and image questions | Stage Tesseract and its English and Turkish data on the Mac. For visual questions, stage the matching projector alongside the model weights and standalone llama.cpp runtime. The Mac and Excalibur guides name the files and checksums. [Mac assets](../../../apple/README.md) · [Linux model setup](../../../server/deploy/README.md) |
| Recordings and spoken replies | Run `python3 stage-whisper.py` from the Apple source directory before compiling, or use its local `--source` option. Stage Kokoro and EMA on the paired Live service for English and Turkish read-aloud. The Watch routes spoken replies through its paired iPhone. [Apple recording setup](../../../apple/README.md#offline-recording-transcription) · [Voice service setup](../../../server/deploy/README.md) |
| Device acceptance | On a disposable Watch/iPhone pair, check audible answers, interruption during playback, offline capture and reconnect, and phone approval before private delivery. The device matrix also covers speaker identity, alerts and on-device rendering. [Physical checklist](../2026-11-27-develop-model-matrix/device-checks.md) |

Existing goals with a recorded PDF removal keep that preference on upgrade. For an older goal whose original task asks for a PDF, an earlier release could acknowledge a removal without recording it. Asking once for text-only updates on that goal saves the preference in the upgraded archive. [Goal storage and migration](../../../server/nex/workspace_schema.py)

All libraries added in this change and the newly selected default weights are free and open source. The sherpa-onnx maintainer confirmed Apache-2.0 for the existing bilingual wake model. The asset notice records the hashes of the graphs and vocabulary used by Nex. On every Apple device, including upgrades, open-source AI is the default. To enable Apple’s offline Speech, system voice or Mac Vision, turn on **Allow Apple on-device AI recovery** in Nex’s speech settings. On the Watch the setting is **Allow Apple voice recovery**. The Apple platform SDKs are proprietary. Older opt-in Gemma 3 weights have Google’s custom terms, and individual optional Piper voices have their own licenses. Nex's model transport uses local sockets. Nex checks external tool declarations locally. The provider controls how its service implements an authorized data operation. [Third-party notices](../../../THIRD_PARTY_NOTICES.md) · [Upstream wake-model clarification](https://github.com/k2-fsa/sherpa-onnx/issues/3802) · [MCP setup](../../../server/README.md#connect-an-mcp-server)
