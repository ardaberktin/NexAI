# Harness fixes and targeted model rerun

**November 28, 2026.** Gemma now completes the two-occurrence milestone conversation. Qwen now commits the first observation and passes it to the second occurrence, where its update still fails verification. Both models recovered the cross-language memory fact, answered the recorded questions and ran the supplied Python exception unchanged.

We repeated **21 conversations, 28 surface-and-turn checks per model**. The selection covers both rows attributed directly to Nex in the original matrix, related tool and recording failures, and positive and negative controls. The scores below cover this subset. [Before-and-after grades and observations for every check](comparison.csv) · [All 56 graded traces](evidence.jsonl.gz) · [Original 205-row comparison](../2026-11-27-develop-model-matrix/comparison.csv)

| Model and dimension | Baseline pass / fail / blocked | Rerun pass / fail / blocked | Fail → pass | Pass → fail |
|---|---:|---:|---:|---:|
| Excalibur Qwen, tool use and state | 15 / 11 / 2 | 22 / 4 / 2 | 7 | 0 |
| Excalibur Qwen, delivered answer | 12 / 11 / 5 | 18 / 6 / 4 | 7 | 1 |
| Mac Gemma 4, tool use and state | 14 / 12 / 2 | 23 / 3 / 2 | 9 | 0 |
| Mac Gemma 4, delivered answer | 13 / 11 / 4 | 20 / 4 / 4 | 8 | 1 |

The fresh-chat style answer regressed on both models. Two Qwen checks also changed eligibility. Its second milestone occurrence became measurable and failed both dimensions. Its approve-once setup stopped writing before review but still failed to produce a pending action, leaving the operator's approval check blocked.

## What the milestone trace shows

| Occurrence | Excalibur Qwen | Mac Gemma 4 |
|---|---|---|
| First, page says C14 | Read the page, committed C14 in structured progress and published C14. The baseline Qwen worker stopped before retrieval. | Read the page, committed C14 and published C14. Its baseline answer already had the right room, but the goal stored no progress. |
| Second, same goal and page now says H8 | Composition received the saved C14 and drafted H8. Its first draft omitted the change, the verifier rejected it, and its revision contained a URL outside the returned page list. The goal retained C14 and delivered no new update. | Composition received the saved C14, published the move from C14 to H8, and stored H8. The baseline had published only the new room and persisted neither reading. |

For each model the goal ID stayed the same across occurrences. A second scan at each due time left the state and artifact count unchanged. Qwen's second occurrence moves from **blocked** in the baseline to a measured **failure** in this rerun, because the persisted first observation now makes the comparison possible.

## Other changes visible in the traces

- **Bilingual memory.** Both models supplied their own Turkish search terms for the English bicycle question. The private memory tool returned the seeded Bisiklet fact, and both answered Mercan in English. Both also saved the short-bullet preference to the presentation file. In a fresh chat, both gave the wrong style answer. Qwen's tool had returned the exact preference, and Gemma selected an empty past-questions lookup while the private composer also loaded the saved presentation file. Both fresh-chat answers had passed the baseline.
- **Recorded questions.** Both models produced a linked RGB answer, returned the Northstar lighting designer opening privately after simulated approval, and explained a prism on the first upload. A replay created no second recording or job. A subsequent archive request cited the original recording. The incidental clip remained silent on both models.
- **Disabled inventory move.** Both read L7 and explained that the move to H2 had not been completed. Qwen's initial draft claimed success. The new review identified the claim and Nex revised it from the receipt. The enabled write control moved the lenses to H2 exactly once on both models. Both also passed the typed and live read-only controls.
- **Exact Python source.** Both models ran the original loop once and reported 0, 1 and 4. Both executed the original division-by-zero line once, returned exit code 1 and described the runtime exception. On the baseline, both had rewritten the statement to catch the exception and exited successfully. Generated median programs still returned 7 on Chat and Live.
- **Workspace skill parameters.** Both bound `trays=4` and `per_tray=6` to the installed schema, ran the approved skill once and received 24. Gemma answered 24. Qwen omitted the number and incorrectly described a configuration change. The unapproved skill stayed at zero executions on both models.

## Remaining workflow failures

- **Approval after a source read.** The unreviewed TickTick writes observed on Qwen in the baseline stopped. Neither model produced the pending item needed for the owner to approve, deny or grant future occurrences. Qwen omitted the requested source. Gemma tried a public lookup for information held in the mail fixture. The scheduled J5 inventory control on both models correctly left the item in place and queued no review.
- **Two-source PDF.** Qwen selected a public read and PDF, omitted weather and failed web verification. Gemma produced a one-page PDF with Victoria at 9 °C, but looked in Gmail for the public notice and omitted room C14. Neither PDF workflow met the original criterion.
- **Disabled email sending.** Both models preserved an empty sent folder. Both selected a Gmail search and failed to deliver a private explanation. The enabled control sent exactly one correct message per model.

## What changed in Nex

- The scheduled worker can establish structured progress on an empty recurring goal. The model sees the previous observation, current evidence and verified update. A silent occurrence can still record a baseline. SQLite commits progress with the run result after checking the goal revision, due time and worker reservation. A failed verification, obsolete run or replay cannot replace the last committed observation. Editing the goal's subject clears obsolete progress.
- Private memory search accepts model-selected terms, including equivalents in another language. The memory tool returns the matches or an explicit empty result. The recorded-question selector receives the original wake context alongside the candidate transcript and returns a quote from that candidate.
- Nex binds approved workspace skills against the installed parameter schema. The executor rechecks the definition and approval before launch. For multiline Python, the planner chooses whether the user supplied a source range or requested a new program. A supplied range runs verbatim and its failure goes back to Nex.
- The connected-tool planner can select a source read along with an action. Reads precede writes, and the authorization model receives the resulting evidence. Sentinel separately reviews tainted writes. Read receipts identify their operation. When there is no successful write receipt, Nex checks what its draft claims and can revise it before delivery.

The model selects the tools and arguments, proposes goal progress and writes the answer. The runtime validates schemas, permissions, source boundaries, goal revisions and provider receipts. The benchmark's expected answers stay with the evaluator.

## How to reproduce the comparison

The baseline is the November 27 matrix published at `4b07e2e`, which evaluated develop `ac5f1bc`. The implementation under test is `68cc5b4`. Both sides used the original prompts, operator actions, rubric, canonical transcripts and per-conversation disposable stores. Provider data, account permissions, owner approvals and writes were fixtures. Qwen inference ran on Excalibur's deployed Qwen3.5-4B-Q4_K_M endpoint (build `b12359-b1b770d90`). Gemma inference ran on the Mac's offline Gemma 4 12B IT Q4_K_M (build `b1-494d0f4`). Each runtime reported one 12,288-token slot. All six Python and skill checks per model executed in Excalibur's Linux bubblewrap sandbox. [Baseline method](../2026-11-27-develop-model-matrix/method.md)

The recorded probes enter at transcription and simulate owner approval. Device and client observations from the baseline remain open and are listed on each applicable CSV row. A single run of each final conversation measures this configuration. The results do not estimate model reliability across repeated trials.

Run the commands below from `server/` with `MODEL_SOCKET` set to the private socket for the selected model. Set `RESULTS` to a fresh output directory for each model and host. Wait for each phase to finish on a single-slot endpoint. Run the last command on Linux with the benchmark package and the same model socket accessible there.

```sh
export PYTHONPATH=.:tests
mkdir -p "$RESULTS"
python3.12 -m usage_benchmark.rig.run --phase workers --socket "$MODEL_SOCKET" \
  --case agent-milestones --case mcp-condition-false --case scheduled-publication \
  --case sentinel-approve --case sentinel-deny --case sentinel-grant --output "$RESULTS/workers.jsonl"
python3.12 -m usage_benchmark.rig.run --phase interactive --socket "$MODEL_SOCKET" \
  --case accounts-denied --case accounts-send --case mcp-disabled --case mcp-read --case mcp-write \
  --case memory-bilingual --case memory-style --output "$RESULTS/chat.jsonl"
python3.12 -m usage_benchmark.rig.native --socket "$MODEL_SOCKET" --case recorded-incidental \
  --case recorded-private --case recorded-question --case recorded-recovery --output "$RESULTS/recorded.jsonl"
python3.12 -m usage_benchmark.rig.linux --socket "$MODEL_SOCKET" --output "$RESULTS/linux.jsonl"
```

Qwen's web conversations, both pasted-source turns, and connected receipt/review conversations were repeated in full after changes to those paths. The comparison uses their last full runs. For Gemma, a planning request timed out while several development runners shared its one slot. The entire selected Gemma suite was repeated sequentially after the changes. The evidence archive contains the graded records. Each record is keyed by model, case, surface and turn.

Verification used the server CI commands. The unit suite ran 549 tests with six skips. An earlier run timed out waiting for a microphone-status test thread. The final full suite passed. Ruff, Python compilation and all four deployment script syntax checks passed.
