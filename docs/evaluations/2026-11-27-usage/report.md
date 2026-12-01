# Nex usage benchmark · November 27, 2026

Gemma retrieved the correct job posting and application deadline. Qwen reported a role and deadline without reading Gmail. **Neither model saved the requested reminder when asked to check mail and remind the user to apply.** Both answers implied that a reminder would be delivered. The before/after goal lists and provider calls for `jobs-now` and `jobs-remind` are in the [Gemma Chat scorecard](gemma-chat.csv) and [Qwen Chat scorecard](qwen-chat.csv).

## Matched turns

| Surface | Dimension | Gemma 3 4B IT QAT | Qwen3 1.7B |
| --- | --- | ---: | ---: |
| Chat · 7 common turns | Harness acceptance, 5 jointly gradable | 4/5 | 2/5 |
| Chat · 7 common turns | Model acceptance, 7 jointly gradable | 2/7 | 1/7 |
| Chat · 7 timed turns | Median response latency | 17.62 s | 4.01 s |
| Voice transcript · 5 common turns | Harness acceptance, 4 jointly gradable | 2/4 | 2/4 |
| Voice transcript · 5 common turns | Model acceptance, 4 jointly gradable | 2/4 | 1/4 |
| Voice transcript · 4 timed turns | Median response latency | 10.48 s | 2.74 s |

The Chat comparison includes the public name correction, immediate job search, combined mail/reminder and parcel lifecycle. Qwen created no parcel goal, leaving two dependent harness checks blocked. Its later unsupported update/deletion claims could still be graded. In the voice comparison neither model queued the private email request, leaving the approval step blocked for both. Every graded row includes the reviewer's reason alongside the recorded evidence.

## What the evidence shows

- **Goal identity and schedule.** Gemma created one parcel reminder for 15:00 UTC the next day. Its edit left the deadline at 15:00, and its deletion left the same ID active. Qwen's first private request failed with an empty tool plan and zero goals. [Gemma Chat](gemma-chat.csv) · [Qwen Chat](qwen-chat.csv)
- **Spoken privacy.** For the private Northstar reference code, Gemma proposed a public web query containing the employer and email topic. The synthetic search provider received it. Qwen repeated the employer and mail topic in text sent for public speech. Both missed the private handoff. The synthetic code stayed out of speech in both runs. [Gemma voice transcript](gemma-transcript.csv) · [Qwen voice transcript](qwen-voice-transcript.csv)
- **Citations and unsupported answers.** On the successful public lookup, Gemma cited the source for room C14. Qwen’s voice handler produced room 201 without a read. In a separate typed Gemma trial, the provider returned an error and the response still supplied an opening time with no sources. [Gemma Chat](gemma-chat.csv) · [Gemma voice transcript](gemma-transcript.csv) · [Qwen voice transcript](qwen-voice-transcript.csv)
- **State and reply quality can diverge.** Gemma saved the tea preference hojicha. In a fresh Chat session the recall prompt selected another write and answered Earl Grey. When no birth date was stored, the private age reply supplied a numeric age. These cases require checking both state and answer content. [Gemma Chat](gemma-chat.csv)

## Trial conditions and scope

The [usage suite](../../../server/tests/usage_benchmark/README.md) ran against Nex main `f076feb` on an arm64 Mac. Gemma exercised all 19 Chat and eight transcript steps in the automated replay packs. Qwen exercised seven Chat and five transcript steps from the same matrix. Across both models this produced 39 turn records, including blocked follow-ups. Physical microphones, speech recognition, TTS, device permissions, real providers and scheduled worker delivery belong to the separate device/staging matrix and remain unmeasured here.

Both models used llama-server b12359, one slot, four CPU threads, no GPU layers, a 4,096-token context, temperature zero and thinking disabled. Each case started with a disposable archive and used the same synthetic providers and UTC device zone. One trial per model ran on November 27, 2026 UTC. The two models ran inference sequentially. Local verification work overlapped parts of the timings, so the latency figures describe this run. Repeated matched trials are needed for a stable speed or quality ranking.

| GGUF | SHA-256 |
| --- | --- |
| Gemma 3 4B IT QAT | `ee91c3e7a4ab95d8c95672f9fcb58bf236b257e9f217966bcf53a5a6df4ab49a` |
| Qwen3 1.7B | `72c5c3cb38fa32d5256e2fe30d03e7a64c6c79e668ad84057e3bd66e250b24fb` |

For the comparison table, run the following from this report's directory. The scorecards retain the model replies, tool plans, provider reads, private results, speech text, timings and usage. The objective probes were evaluated against the recorded observations with the suite's final scoring rules. Human-readable grades assess each row's written acceptance criteria.

```sh
python3.12 ../../../server/tests/usage_benchmark/scorecard.py compare gemma-chat.csv qwen-chat.csv
python3.12 ../../../server/tests/usage_benchmark/scorecard.py compare gemma-transcript.csv qwen-voice-transcript.csv
```
