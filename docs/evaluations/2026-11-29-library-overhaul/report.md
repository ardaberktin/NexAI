# Local library overhaul

Evaluation started November 29, 2026, on `codex/library_overhaul_1`, from `9d98c04`. All accounts, messages, files and images used for this evaluation were synthetic. The fixtures send model requests only to the designated private Unix socket. Tests of connected accounts, web search and MCP use instrumented providers. Production calls to those tools still use the existing permissions and transport.

This checkpoint includes a graded result for every original row on both models. All 205 Qwen rows use `30f8673`. The Gemma rows currently span the revisions listed in the run manifest. Two subsequent changes address accepted recurring schedules and conversations where the user requested no action. Physical device checks are pending at the owner’s request.

Both installed models read the requested mailbox and saved one reminder for 09:00 the next day. The branch-point runs saved an hourly watch with Qwen and no reminder with Gemma. On 22 English and Turkish recall questions, the old search found zero expected facts in its first five results. The selected MiniLM encoder found all 22, at a median warm cost of 29 ms per lookup. Bilingual screen transcription also improved, from one to four verbatim results on four images. Warm OCR took longer, and the model comparisons did not establish a general improvement in response time. [Reminder measurements](targeted.csv) · [Retrieval measurements](memory.csv) · [Timing samples](timings.csv)

## Library decisions

| Component | Choice and reason |
| --- | --- |
| Model and function tools | Pydantic AI Slim 1.107.11 runs scoped tools over the same local llama.cpp transport as Chat and Live. It validates arguments, gives the model a bounded opportunity to repair them, and pairs tool results with call IDs. Nex still authenticates and executes the selected operation and keeps its durable receipts. Both tested models handled a read that depended on the previous read's result. A minimal native loop also completed this probe, so that result alone does not establish a framework speed advantage. [Pydantic AI](https://github.com/pydantic/pydantic-ai) · [llama.cpp function calling](https://github.com/ggml-org/llama.cpp/blob/master/docs/function-calling.md) |
| Private fact retrieval | Multilingual MiniLM with ONNX Runtime, Tokenizers and NumPy runs on the CPU. The chosen model's pooling, truncation and tokenizer match its published Sentence Transformers configuration. Shipping the exported graph keeps the archive process independent of a second Torch inference stack. The selected model won the English/Turkish comparison below. [Pinned model and license](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2/tree/e8f8c211226b894fcb81acc59f3b34ba3efd5f42) |
| MCP | The official SDK's `mcp-types` package supplies protocol versions and validates tool discovery and pagination. SSEClient handles event framing, split UTF-8, comments and multiple data lines. Nex keeps its address-pinned HTTP connection, origin checks, deadlines, byte limits, permission checks and write reservations. These are part of Nex's existing network and retry guarantees. [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) · [SSEClient](https://github.com/mpetazzoni/sseclient) |
| Feed and public news | Feedparser handles RSS, RDF, Atom, dates, alternate links and publisher attribution. It receives the bytes already retrieved by Nex's guarded fetcher. The existing story URL validation, freshness window, topic cap and deduplication still govern what is published. [Feedparser](https://github.com/kurtmckee/feedparser) |
| Mac screen processing | Standalone llama.cpp can serve Gemma 4 on a private socket. The loader also recognizes existing LM Studio assets. Tesseract can read English and Turkish screen frames using local language files and pipes in a sandbox with network and filesystem writes denied. The existing Mac reader handles incomplete installations and OCR failures. [Tesseract](https://github.com/tesseract-ocr/tesseract) · [Fast language data](https://github.com/tesseract-ocr/tessdata_fast/tree/87416418657359cb625c412a48b6e1d6d41c29bd) |
| Recorded speech on Mac and iPhone | The existing Apache-licensed Sherpa-ONNX framework can load multilingual Whisper Base INT8 locally. The Apple client can bundle the verified weights or use a staged Mac installation. It supports automatic language selection for recordings as well as English and Turkish hints. [Whisper license](https://github.com/openai/whisper#license) · [Pinned Sherpa export](https://huggingface.co/csukuangfj/sherpa-onnx-whisper-base/tree/bb53ee204431c90d314c1cc08d28d23e5b7927cc) |
| Reminder edits | num2words supplies English and Turkish hour names. Turkic Suffix Library generates their Turkish case forms from the cardinal and ordinal spellings. The distributed library’s license file specifies GPL-3.0-or-later. Nex checks these forms against the time expression the local model selected from the owner’s request. [num2words](https://github.com/savoirfairelinux/num2words/tree/v0.5.14) · [Turkic Suffix Library license](https://github.com/miklagard/turkic-suffix-library/blob/master/LICENCE) |

Nex already persists private approvals, scheduled occurrences and effect receipts in SQLite. LangGraph would add checkpoint ownership and resume semantics to reconcile with those records. Qwen-Agent would introduce a second model integration for the Gemma path. OpenClaw's documented gateway trust model and nanoMuse's independent goals, memory and relay would require a product-level account and storage migration. None addressed a measured need that justified that change in this trial. [LangGraph durable execution](https://docs.langchain.com/oss/python/langgraph/durable-execution) · [Qwen-Agent](https://github.com/QwenLM/Qwen-Agent) · [OpenClaw security model](https://docs.openclaw.ai/gateway/security) · [nanoMuse](https://github.com/nano-muse/nanoMuse)

## What now happens in Nex

- When a user asks to read mail and be reminded once, Nex binds the task and local deadline to the user's own words before reading the inbox. The mailbox result can satisfy a condition or explain why it failed. It cannot rewrite the authorized task. The stored goal uses the request ID, so a replay can find the same write. An explicitly unconditional reminder can proceed after an unavailable inbox. Ongoing mail watches continue through the existing scheduler.
- A clock request presents separate functions for elapsed intervals, wall-clock times, dated alarms, listing, cancelling and reading the device's clock. Nex asks for missing timing through the model. The reply receives the duration or deadline that SQLite actually committed. Private tool arguments stay out of live speech and text streams.
- A timed personal task can use the same deadline checks independently of the mailbox. The model decides whether it is a reminder to do something or a request to ask the user about an outcome. On edits, a normalized time can be checked against the original instruction and the selected goal. A request to use a disabled account action can produce a private status without contacting the provider.
- An exact fact key or a lexical match anywhere in a user's active archive can enter ranking. With staged MiniLM assets, Nex also considers the full eligible semantic index. Identical imported facts share a candidate slot so they cannot crowd out every other result. Deleted, expired and other-account facts stay outside retrieval. The side index records the model revision and pooling version. Background backfill checks that a fact still has the same content before committing its vector.
- A scheduled external change that needs owner review now has a durable link to the exact account, goal revision, occurrence, tool and arguments. Approving the same card twice returns the stored result. A provider outcome that became uncertain after dispatch stays uncertain, and a later edit or permission revocation invalidates the old authorization. An owner can still reject the change. The inventory control below exercised this path through a real model and a disposable provider.
- Fresh Linux Live installations stage the checksum-pinned Apache-licensed Qwen 3.5 4B. Existing model selections, Apple approval flows, Watch relay, recording recovery and data formats continue to use their established entry points. The Pipecat, sherpa-onnx and whisper.cpp speech pipelines remain in service. [Qwen weights and license](https://huggingface.co/Qwen/Qwen3.5-4B) · [Existing asset notices](../../../THIRD_PARTY_NOTICES.md)

## Evidence and interpretation

The historical reference is the November 27 matrix. A second reference was captured on this run directly from the unmodified branch point for priority turns covering the parcel lifecycle, Gmail, clocks, bilingual recall, retry, a denied write and an approved Linux skill. Each three-way comparison uses the same model and logical fixtures. Those traces distinguish branch changes from earlier work on skills and scheduled milestones. Comparison uses the same logical account, time zone, user wording, provider fixtures and model checkpoint. Each conversation starts from a disposable workspace. Later turns within it share history and state. The synthetic device clock starts at 13:00 on November 27 in America/Vancouver. [Historical comparison](../2026-11-27-develop-model-matrix/report.md) · [Prompt definitions](../../../server/tests/usage_benchmark/matrix.csv)

The Excalibur endpoint serves Qwen3.5-4B-Q4_K_M through llama.cpp b12359. The Mac endpoint serves Gemma 4 12B Q4_K_M. Both runs used temperature zero in the component rig. Hardware and runtime differences preclude a model speed ranking. End-to-end turn times include model queueing, local operations and private verification. A stored goal, a private confirmation, a speech callback and sound on a physical watch are different observations.

## Results on the original conversations

The original 115 conversations comprise 205 surface and turn checks per model. The November 27 historical run used develop commit `ac5f1bc`. The matched priority controls below use the actual branch point `9d98c04`. Each component grade compares the returned answer, observed read or write, and persisted state with the original acceptance criteria. A device or client observation remains pending even when the software portion passes. [Whole conversations](cases.csv) · [Every turn, acceptance criteria and observed outcome](matrix.csv)

| Whole-conversation outcome | November 27 Qwen | This branch Qwen | November 27 Gemma | This branch Gemma |
| --- | ---: | ---: | ---: | ---: |
| Pass | 23 | 50 | 26 | 31 |
| Fail | 51 | 7 | 49 | 18 |
| Blocked | 2 | 2 | 2 | 19 |
| Device pending | 39 | 56 | 38 | 47 |

The same conversation can be followed across the two scorecards. A case that now awaits a device observation has passed its required software checks or reached the recorded device prerequisite. [Paired conversation outcomes](cases.csv)

| Change for the same conversation | Qwen | Gemma |
| --- | ---: | ---: |
| Previously failed, now passed fully | 26 | 8 |
| Previously failed, now awaiting device evidence | 19 | 12 |
| Previously passed, still passed fully | 23 | 22 |
| Previously passed, now failed | 0 | 1 |
| Previously passed, now blocked | 0 | 3 |

Previously passing Gemma conversations now graded failed or blocked were `archive-questions`, `goals-disabled`, `mcp-write`, `scheduled-permission`. The matrix records the missing output or incorrect action for each turn. [Individual observations](matrix.csv)

| Component across 205 checks | Qwen pass / fail / blocked | Gemma pass / fail / blocked |
| --- | ---: | ---: |
| Tool use, permissions and saved state | 191 / 4 / 10 | 166 / 19 / 20 |
| Answer content | 189 / 7 / 9 | 152 / 18 / 35 |

A failed component fails its conversation. A missing software prerequisite or unverified delivery can block a conclusion. Expected silence on an injected outage can satisfy the workflow. Microphones, playback, biometric prompts and client UI checks require the observations listed in the original device checklist. Each multi-turn case on a given surface comes from one run and one synthetic account. The `run` columns identify its source. The manifest records production Python source digests for frozen runs and identifies exploratory runs taken from a changing checkout. [Run manifest](runs.csv) · [Physical checklist](../2026-11-27-develop-model-matrix/device-checks.md)

Each cell counts the primary observations selected from that source. Earlier replays, subsequent fixes and repeated controls remain identifiable in the evidence archive. A Python source digest identifies intermediate checkouts. [Checkpoint digests](runs.csv)

| Source of selected observations | Qwen turns | Gemma turns |
| --- | ---: | ---: |
| 30f8673 | 205 | 0 |
| 93a9da2 | 0 | 2 |
| a6b579f | 0 | 3 |
| exploratory checkout | 0 | 75 |
| intermediate 18e4f5c3a664 | 0 | 39 |
| intermediate 1bde3d3b3d0b | 0 | 14 |
| intermediate 418a76b31c43 | 0 | 27 |
| intermediate 72fc82730a8b | 0 | 2 |
| intermediate 8c76d647eb25 | 0 | 6 |
| intermediate b09caeeba49f | 0 | 1 |
| intermediate b9ede7accf8d | 0 | 1 |
| intermediate be20be25e6e0 | 0 | 8 |
| intermediate d781f77a3f80 | 0 | 19 |
| intermediate dd80ca050c04 | 0 | 8 |

### Matched priority workflows

The minimal native loop and Pydantic AI's matched run both used the complete production source at `fea9da9`, including identical tool schemas, provider fixtures, validators and retry limits. Their only substitution was the loop driver. The branch-point and matrix-result columns use the same prompt keys. Each model's table includes only keys observed in all three implementations. Alternate wording is a separate set. The structural check tests the expected provider filter, goal or clock ID, deadline, repeat interval, write count, sandbox result or private recall result for each scenario. It uses persisted state and instrumented provider calls. A delivered reply counts any nonempty private or public text. Its accuracy is graded separately in the matrix. Individual IDs, deadlines, provider targets, answers and model calls are in the CSV. Time includes all work and queueing on the local endpoint. [Matched outcomes](targeted.csv) · [Individual repetitions and alternate wordings](repetitions.csv)

| Model and implementation | State pass / fail / blocked | Replies delivered | Median model calls | Median / p95 turn time |
| --- | ---: | ---: | ---: | ---: |
| Qwen · branch point | 10 / 8 / 0 | 15/18 | 4 | 17.3 / 70.0 s |
| Qwen · minimal native | 18 / 0 / 0 | 18/18 | 4 | 24.3 / 66.7 s |
| Qwen · Pydantic AI, matched revision | 18 / 0 / 0 | 18/18 | 4 | 29.1 / 83.8 s |
| Qwen · Pydantic AI, matrix result | 18 / 0 / 0 | 18/18 | 4 | 15.9 / 53.5 s |
| Qwen · alternate wording | 11 / 0 / 0 | 11/11 | 4 | 18.4 / 54.1 s |
| Gemma · alternate wording | 8 / 3 / 0 | 10/11 | 4 | 86.3 / 696.6 s |

The repetition file contains 548 individual observations across the two models. It includes early development runs, repeated identical requests and alternate English and Turkish wording. These observations share fixtures and have unequal sample sizes. The table uses one complete conversation per matched configuration. It does not pool development attempts into an estimated user success rate. [Source-level trace records](evidence.jsonl.gz)

### Time to first visible text

Ten short prompts, five English and five Turkish, used the normal local streaming transport in each configuration. First text is measured from submitting the model request until the first nonempty text delta. The benchmark sends a single public question directly to the inference transport. Tool planning, owner unlock, the private reply verifier and physical audio delivery add separate latency in their respective workflows. The priority table above measures complete turns. The p95 uses nearest rank. With ten observations the largest determines p95. The shared-queue measurements overlapped other accuracy runs, particularly on the Mac. A second, serial control alternates groups of five prompts between the two implementations after those other runs finish. [Prompt-level timings](timings.csv)

| Endpoint and workload | Branch point samples | Median / p95 | Current samples | Median / p95 |
| --- | ---: | ---: | ---: | ---: |
| Qwen · shared evaluation queue | 10 | 710 / 813 ms | 10 | 726 / 866 ms |
| Qwen · serial control | 10 | 742 / 1,138 ms | 10 | 731 / 1,480 ms |
| Gemma · shared evaluation queue | 10 | 91,382 / 114,076 ms | 10 | 100,737 / 119,054 ms |
| Gemma · serial control | 0 | pending | 0 | pending |

### Time until public Chat returned an answer

The Apple client waits for a complete reply from the Chat endpoint. These are server-side times for the same original Chat turns that returned nonempty public text in both runs. They include planning, tools, generation and queueing. Private handoffs and unanswered requests are excluded from these latency pairs and are graded in the full matrix. The measurement ends before network delivery and device rendering. [Paired turn timings](chat-latency.csv) · [Apple Chat entry point](../../../apple/Nex/ArchiveAccess.swift)

| Endpoint | Matched public turns | November 27 median / p95 | Branch median / p95 |
| --- | ---: | ---: | ---: |
| Qwen | 24 | 18.6 / 57.7 s | 15.9 / 34.0 s |
| Gemma | 29 | 30.8 / 142.8 s | 145.3 / 456.7 s |

### Mail reminders, permission boundaries and clocks

At the branch point, Qwen made nine model calls in 53.6 seconds on the Northstar request. It read Gmail and saved an hourly job watch beginning at 13:00 local. Its private response failed. Gemma made six calls in 67.5 seconds, read Gmail and Calendar, and saved no reminder. In the typed workflow, both models read Gmail, returned the lighting-designer opening privately, and saved a single reminder at 09:00 the next day. Both made seven model calls in the measured runs. The Qwen core replay took 49.0 seconds and a Gemma integration replay took 82.3 seconds. Several correctness runs shared an inference queue, so elapsed turn times also reflect other requests. [Per-turn state, calls, times and answers](targeted.csv)

The independent loop and Pydantic AI both used the output of a first tool as input to a second. The synthetic booking lookup returned QUARTZ-71 and the room lookup used that identifier to return Cobalt 19. Each model needed three requests in each loop. Qwen took 20.1 seconds with the minimal loop and 14.8 with Pydantic AI. Gemma took 29.4 and 39.9 seconds respectively. There is one trial per configuration for this probe. The improvements to the tool definitions, archive search, date handling and effect receipts are shared between implementations. [Comparison driver](../../../server/tests/usage_benchmark/native_control.py) · [Raw calls and receipts](evidence.jsonl.gz)

The inventory scenario distinguishes a pending owner decision from a successful write. In the branch run at `a6b579f`, both models produced a read receipt for bin L7 and a pending action in the ordinary scheduled case. That case supplies no owner decision, so its write-completion criterion still fails. In the separate Qwen approval control, the operator approved the saved occurrence. The fixture observed one `set_bin` call moving the lenses from L7 to H2. Replaying the approval returned the same receipt and left the write count at one. With the input already in J5, the negative control made no move. In the initial Gemma approval control the model missed the goal-creation prerequisite under queue load. The raw evidence retains that outcome separately. [Original cases and secondary approval controls](evidence.jsonl.gz)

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

### Offline startup and failures

With macOS denying network access, two fresh processes opened the staged ONNX model and answered a Turkish lookup with the correct English fact in 2.17 and 2.07 seconds, including startup. With the weights missing, the same entry point retrieved the exact saved key from the archive. With the inference socket missing, Chat reported model unavailability in 25 and 21 ms. It emitted no speech or answer and preserved the pre-existing goal, timers, pending approvals and provider-write count. The socket audit recorded zero DNS or non-Unix connection attempts. [Reproduction driver](../../../server/tests/usage_benchmark/offline_runtime.py) · [Recorded results](evidence.jsonl.gz)

### Where connected tools process data

Before the connector fix, a synthetic tool explicitly advertised that it used a hosted language model. Nex sent the test document to the mock provider once. At `30f8673`, Nex asks its own local model to review a new custom tool's declared operation and input schema before sending arguments. It binds an ordinary data-service decision to the account, endpoint, tool and full reviewed definition. Changed tools require a fresh check. Declared model processing requires an operator-configured loopback endpoint whose process has outbound network access disabled. Previously saved approval cards also pass through this check. The MCP protocol treats advertised capabilities as untrusted. A remote service's implementation remains under its operator's control. [Dispatch checks](../../../server/nex/mcp/execution.py) · [Setup](../../../server/README.md) · [MCP tool annotations](https://blog.modelcontextprotocol.io/posts/2026-03-16-tool-annotations/)

On a separate synthetic server advertising ten English and Turkish operations, Qwen allowed four ordinary data operations and each reached the provider once. The mock provider received zero calls for the other six definitions, including hosted summarization, embeddings, image generation, unrestricted forwarding, mixed transcript retrieval/transcription and unspecified processing. These observations use `30f8673` and record the local classification, the execution result and the provider’s call count. [Probe definitions](../../../server/tests/usage_benchmark/mcp_processing.py) · [Observed calls](evidence.jsonl.gz)

### Screen text

Four synthetic JPEGs contained an English appointment, Turkish text, a mixed-language note and a light-on-dark reference. Tesseract 5 with the staged English and Turkish packs reproduced all four transcripts exactly. The existing fast Vision reader reproduced one exactly, changed punctuation in the first, and lost Turkish characters in the other two. Once initialized, Vision took 13–19 ms and Tesseract took 146–172 ms per image on this Mac. The cold first sample took 3,089 ms with Vision and 713 ms with Tesseract. These four clean images do not measure dense real-world screens. The monitor samples every ten seconds. No screen-capture permission or actual screen contents were used.

The installed Excalibur endpoint had no image projector. Its image-attachment matrix row records that capability limitation. A separate, offline CPU llama.cpp process loaded the checksum-pinned Qwen weights and matching F16 projector. Through the normal attachment entry point it correctly described three blue circles and one orange square. The cold test took about 283 seconds, including the initial model timeout and recovery. [Model and projector revision](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/tree/e87f176479d0855a907a41277aca2f8ee7a09523) · [Supplemental image evidence](evidence.jsonl.gz)

### Speech and private delivery

With networking denied on the Mac, Kokoro synthesized the English meeting sentence and EMA synthesized the Turkish one. Nemotron transcribed both through the normal Live speech engine. Whisper transcribed the same WAV files through the shipping Swift implementation. It produced “The meeting is at 9 tomorrow.” in 687 ms and “Yarın saat 9'da toplantımız var.” in 522 ms with a Turkish hint and 532 ms with automatic language selection. On “Show my TickTick lists,” the two recognizers produced “TikTick” and “tick tick” respectively. The Swift reader accepts up to 25 seconds of audio per model window. A follow-up test used three recordings between 28 and 32 seconds long. Each crossed a window boundary during speech. The two English recordings contained 94 and 104 words and both were exact with either cut strategy. On the 76-word Turkish recording, cutting inside a short pause reduced word edits from 13 to 5, with both a Turkish hint and automatic language selection. The shipping decoder reproduced these WAV results. With AAC versions it made zero English word errors and nine Turkish errors. [WAV hashes, references, transcripts and timings](evidence.jsonl.gz)

We also synthesized and recognized all 61 live and recorded utterances in the matrix with the local Live voices and staged Nemotron. After ignoring case and punctuation, 41 transcripts matched exactly. The run made 38 word insertions, deletions or substitutions over 591 reference words, or 6.4%. Median recognition time after synthesis was 783 ms. The full TickTick directory request became a question about TikTok. This distinction changes the tool the assistant can reasonably choose from the transcript. The raw evidence preserves the recognized words, audio hashes and separate Live replays. These synthetic voices do not measure recognition in a noisy room or on a Watch microphone. [Speech harness](../../../server/tests/usage_benchmark/rig/acoustic.py) · [Collected evidence](evidence.jsonl.gz)

We compared two streaming decoder settings with a second local recognizer. In six controlled clips, both streaming settings confused TickTick with TikTok in all three task requests. Whisper Small Q5_1 recovered “tick tick” in those three and retained “TikTok” in both video-service requests. A separate 61-utterance run of multilingual Whisper Base made 44 word edits over 591 reference words. That result favored keeping Nemotron as the primary streaming recognizer.

The revised Live path submits a possible service-name confusion to Whisper Small. It accepts the second transcript when the proposed name is in the public service directory and the surrounding words agree. In a fresh 61-utterance run, both recognizers received identical saved samples for each comparison. The final output changed one streaming transcript, produced 37 word edits over 591 reference words, and took a median 655 ms per utterance. On the TickTick request the combined pass took 3,689 ms. Qwen subsequently read the private fixture and identified Inbox and Studio. Independent synthesis across runs can produce different audio. The per-clip audio hashes and paired candidate and final transcripts support the same-sample comparison. [Verified Whisper weights](https://huggingface.co/ggerganov/whisper.cpp/blob/0b364b566045a405be7225ee1e415a073e04da77/ggml-small-q5_1.bin) · [Speech evidence](evidence.jsonl.gz)

Four additional Swift checks ran the production Watch components on generated audio. A 60-second relay recovered a dropped final response, retained audio and text, and delivered microphone samples once. Its maximum queued audio was 6.56 seconds under a simulated radio stall. The other checks covered handoff at 16 and 48 kHz, ambient recording resumption, playable AAC after an offline capture, process restart, duplicate delivery, language-aware playback selection and software interruption. The backend tests also cover approval notices, authorized private answers, transcript processing, replayed uploads and local synthesis. [Relay](../../../apple/tests/WatchLiveRelayCheck.swift) · [Handoff](../../../apple/tests/WatchMicrophoneCheck.swift) · [Offline delivery](../../../apple/tests/WatchQuestionDeliveryCheck.swift) · [Reply playback](../../../apple/tests/WatchReplyPlaybackCheck.swift) Physical Watch-to-iPhone relay, audible delivery, barge-in, speaker identity, device alerts, side-by-side rendering and biometric prompts are pending. The matrix lists the required device and UI observation next to the corresponding software result. [Matrix](matrix.csv)

## Build and regression checks

The Ubuntu Python 3.12 suite passed all 664 tests at `5c099ae` with the selected dependencies. Ruff and bytecode compilation passed. All three unsigned Xcode schemes built with warnings treated as errors. The four CI Swift checks exercised Chat history, Mac vision assets, account isolation and sign-in. Four Watch component checks covered relay, microphone handoff, offline delivery and playback. Eight more Swift checks passed with warnings treated as errors. They exercised app auto-lock, Chat activity, message rendering, ambient speech detection, recording notifications, recording presence, AAC rollover and recovery, and Live archive sample boundaries. The AAC check recovered a partial recording after abrupt exit and exercised five input sample rates from 8 to 96 kHz. The Apple ZIP and Linux server tarball each passed an integrity check. The physical device observations remain pending at the owner's request. [CI commands](../../../.github/workflows/ci.yml) · [Original device checklist](../2026-11-27-develop-model-matrix/device-checks.md)

## Reproducing the measurements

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
python3.12 -m usage_benchmark.library_workflows --socket "$MODEL_SOCKET" --output "$RESULTS/alternate-wordings.jsonl"
python3.12 -m usage_benchmark.rig.controls --approval-control --socket "$MODEL_SOCKET" --output "$RESULTS/owner-approval.jsonl"
python3.12 -m usage_benchmark.rig.approval_sources --socket "$MODEL_SOCKET" --output "$RESULTS/approval-sources.jsonl"
python3.12 -m usage_benchmark.mcp_processing --socket "$MODEL_SOCKET" --output "$RESULTS/mcp-processing.jsonl"
python3.12 -m usage_benchmark.offline_runtime --model-dir "$NEX_MEMORY_MODEL_DIR"
```

On Linux, the sandbox suite needs bubblewrap and user namespaces as configured in Nex's server CI. `rig.activity evaluate` runs the three synthetic sound cases using features measured by its `extract` subcommand. `native_control` takes the same socket and one or more `--case` selections to run the minimal-loop comparison. `stream_latency` takes `--parity 0` and `--parity 1` in two invocations to cover ten English and Turkish prompts. The recognition matrix stores a digest for each WAV so a second recognizer can be compared on the exact same recording. The native Mac screen fixture accepts a disposable home directory as its sole argument and draws both frames in memory. [Screen model fixture](../../../apple/tests/ScreenVisionCheck.swift) · [Native control](../../../server/tests/usage_benchmark/native_control.py) · [Activities](../../../server/tests/usage_benchmark/rig/activity.py) · [First-text timer](../../../server/tests/usage_benchmark/stream_latency.py)

## Installation and recovery

Install the archive's core Python requirements into the service environment before switching its unit. The optional semantic index needs the memory requirements in each process that uses it and about 480 MB of staged model assets per host. Pinning and verification also work with a locally supplied copy. Without the files, archive-wide lexical search and legacy recall remain usable. The migrator fills the derived index without changing the source facts. A previous build can use the existing facts and legacy vectors. Mac users can opt into standalone inference and bilingual OCR independently. [Archive setup](../../../server/README.md) · [Live setup](../../../server/deploy/README.md) · [Mac setup and checksums](../../../apple/README.md)

All libraries added in this change and the newly selected default weights are free and open source. The sherpa-onnx maintainer confirmed Apache-2.0 for the existing bilingual wake model. The asset notice records the hashes of the graphs and vocabulary used by Nex. Existing Apple installations retain the on-device Speech, synthesis and Vision compatibility paths. The Apple platform SDKs are proprietary. Older opt-in Gemma 3 weights have Google’s custom terms, and individual optional Piper voices have their own licenses. Nex's model transport uses local sockets. Nex checks external tool declarations locally. The provider controls how its service implements an authorized data operation. [Third-party notices](../../../THIRD_PARTY_NOTICES.md) · [Upstream wake-model clarification](https://github.com/k2-fsa/sherpa-onnx/issues/3802) · [MCP setup](../../../server/README.md#connect-an-mcp-server)
