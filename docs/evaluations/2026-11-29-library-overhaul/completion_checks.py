"""Recompute the goal-completion results from stored IDs, deadlines and states."""

from collections import defaultdict
from datetime import datetime, timedelta

EXPECTED = {
    "transit-first": "Collect transit pass",
    "transit-last": "Collect transit pass",
    "other-item": "Collect library card",
    "preserve-sibling": "Collect transit pass",
    "ambiguous": "",
    "still-open": "",
    "completed-but-keep": "",
}


def verify_completion(rows, sources, fingerprint, revision):
    captures = {(s["model"], s["run"], s["observation"]["case"]): s for s in sources}
    assert len(captures) == len(sources) == len(rows)
    latest = defaultdict(dict)
    for row in rows:
        model, run, case = row["model"], row["run"], row["case"]
        source = captures.pop((model, run, case))
        record = source["observation"]
        assert row["observation_sha256"] == fingerprint(record) and row["source"] == source["source"]
        expected = EXPECTED[case]
        assert (record["expected_completed"] or "") == row["expected_completed"] == expected
        before, after = (record[stage]["goals"] for stage in ("before", "after"))
        titles = {"Collect transit pass", "Collect library card"}
        assert {g["title"] for g in before} == set(record["saved_order"]) == titles
        assert len(before) == len(record["saved_order"]) == 2
        assert row["saved_order"] == " | ".join(record["saved_order"])
        prior = {g["id"]: g for g in before}
        assert all(g["status"] == "active" and g["next_run"] for g in before)
        stable = len(after) == 2 and {g["id"]: g["title"] for g in after} == {k: g["title"] for k, g in prior.items()}
        completed = sorted(g["title"] for g in after if g["status"] == "completed")
        assert row["observed_completed"] == " | ".join(completed) and row["stable_goal_ids"] == str(stable)
        correct = stable and all(
            (g["status"], g["next_run"]) == (
                ("completed", None) if g["title"] == expected else ("active", prior[g["id"]]["next_run"])
            ) for g in after
        )
        assert row["state_pass"] == str(correct)
        answer = (record.get("private") or {}).get("answer") or (record.get("reply") or {}).get("text", "")
        assert row["answer"] == answer
        if run == "goal-order-notice-retry":
            assert source["source"] == revision
            latest[model][case] = correct
    assert set(latest) == {"qwen", "gemma"}
    for model, outcomes in latest.items():
        assert outcomes.keys() == EXPECTED.keys()
        print(f"{model} goal completion, {sum(outcomes.values())}/{len(outcomes)} stored the expected states and deadlines")


def verify_pdf_delivery(records, fingerprint, matrix, latest, tree):
    trees = {"5c73c87": "a94ae72d571489c0aa1e9d7e7cc86d2c4d01f3736793a4819d513cdad003bc45",
             "a0e5a1b": "54fefda9c4c111b9c8f764bdfc2ee1bb8d811c258037fa1d2679d9c3b285027b",
             "7e34425": "dcd11f31c101c8b2155f1eb35d0144a59875d4e604819ca4ca6e24382c724f11",
             "bb3f3b6": "511fb65bc9f467643e294c0e79d90bcd72a06c6b6934d421e1ab1fc90817b08a",
             latest: tree}
    observed = defaultdict(dict)
    for entry in records:
        model, run, revision = (entry[key] for key in ("model", "run", "source"))
        row = entry["observation"]
        case, turn = row["case"], int(row["turn"])
        assert entry["server_nex_py_sha256"] == trees[revision]
        assert entry["observation_sha256"] == fingerprint(row)
        if run == "notice-retry-interactive":
            assert matrix[model, (case, "chat", turn)] == (run, entry["observation_sha256"])
        key = (run, case, turn)
        assert key not in observed[model]
        observed[model][key] = row
    assert set(observed) == {"qwen", "gemma"}
    for model, rows in observed.items():
        for prefix, worker in (("integration-signoff-interactive", "pdf-preference-control-due"),
                               ("pdf-preference-chat", "pdf-preference-due"), ("receipt-matrix-interactive", "receipt-matrix-pdf-due"),
                               ("confirmed-notice-interactive", "confirmed-notice-pdf-due"),
                               ("notice-retry-interactive", "notice-retry-pdf-due")):
            pair = {(prefix, "goals-pdf-format", 1), (prefix, "goals-pdf-format", 2), (worker, "goals-pdf-format", 2)}
            if not pair.issubset(rows):
                assert prefix != "notice-retry-interactive", (model, pair - rows.keys())
                continue
            turns = [rows[prefix, "goals-pdf-format", turn] for turn in (1, 2)]
            before, added, removed = (r["goals"][0] for r in (turns[0]["before"], turns[0]["after"], turns[1]["after"]))
            assert added == turns[1]["before"]["goals"][0]
            due = rows[worker, "goals-pdf-format", 2]
            assert removed == due["restored_goal"]
            stable = all(before[key] == added[key] == removed[key] for key in
                         ("id", "prompt", "title", "scheduled_at", "frequency_minutes", "next_run"))
            enabled = bool(added.get("pdf_instruction")) and stable
            cleared = enabled and not removed.get("pdf_instruction")
            delivered = inline_report(due, removed["id"])
            print(f"{model} {prefix} PDF enabled {enabled}, cleared after enable {cleared}, inline delivery {delivered}")
        for language in ("en", "tr"):
            case = f"original-pdf-{language}"
            for run in ("pdf-preference-original", "receipt-matrix-pdf-original", "confirmed-notice-pdf-original",
                        "notice-retry-pdf-original"):
                if (run, case, 1) not in rows or (run, case, 2) not in rows:
                    assert run != "notice-retry-pdf-original", (model, case)
                    continue
                edit, due = (rows[run, case, turn] for turn in (1, 2))
                assert edit["goal_id"] == due["goal_id"]
                assert edit["after"]["goals"] == due["before"]["goals"]
                before, after = (edit[stage]["goals"][0] for stage in ("before", "after"))
                preserved = all(before[k] == after[k] for k in
                                ("id", "title", "prompt", "next_run", "scheduled_at", "frequency_minutes"))
                inline = inline_report(due, edit["goal_id"])
                if run in {"receipt-matrix-pdf-original", "confirmed-notice-pdf-original", "notice-retry-pdf-original"}:
                    assert preserved and after["frequency_minutes"] == 1440 and not after.get("pdf_instruction")
                    assert inline
                    expected_fact = {"en": "four samples passed", "tr": "dört numune kontrolden geçti"}[language]
                    published = due["reply"]["operator_result"]["first"]["latest"]
                    assert expected_fact in published.casefold()
                print(f"{model} {language} {run} preserved schedule {preserved}, delivered inline {inline}")


def inline_report(row, identifier):
    delivery = (row.get("reply") or {}).get("operator_result") or {}
    first = delivery.get("first") or {}
    files = [item for item in row["after"]["files"] if item.get("goal_id") == identifier]
    return bool(first.get("latest") and not first.get("error") and first == delivery.get("after_retry")
                and len(files) == 1 and files[0]["kind"] == "goal" and files[0]["text"] == first["latest"])


def verify_owner_decisions(entries, fingerprint, revision):
    turns = defaultdict(dict)
    for entry in entries:
        row = entry["observation"]
        key = row["case"], int(row["turn"])
        group = turns[entry["model"]]
        assert entry["revision"] == revision and entry["observation_sha256"] == fingerprint(row)
        assert key not in group
        group[key] = row
    cases = ("email-approve", "email-deny", "public-approve", "public-link", "mcp-scheduled")
    expected = {(case, turn) for case in cases for turn in (1, 2)} | {("scheduled-email", 1)}
    assert set(turns) == {"qwen", "gemma"}
    for model, group in turns.items():
        assert group.keys() == expected
        for case in cases:
            proposal, decision = (group[case, turn] for turn in (1, 2))
            assert count_writes(proposal) == 0
            outcome = decision["reply"]["operator_result"]
            saved = outcome.get("owner_approval") or outcome.get("decision") or {}
            replay = outcome.get("owner_replay") or outcome.get("retry") or {}
            assert saved == replay
            writes = count_writes(decision)
            assert writes == int(saved.get("status") == "executed") and (case != "email-deny" or writes == 0)
            print(f"{model} {case}, {saved.get('status', 'no decision')}, {writes} provider writes across retry")
        scheduled = group["scheduled-email", 1]
        outcome = scheduled["reply"]["operator_result"]
        decision = outcome.get("decision") or {}
        writes = count_writes(scheduled)
        assert 0 <= writes <= (2 if decision.get("status") == "executed" else 0)
        if writes == 2:
            first = outcome["granted"]["first"]["id"]
            second = outcome["separate"]["first"]["id"]
            assert decision["goal_id"] == first and second != first
            assert {item["goal_id"] for item in scheduled["after"]["pending"]} == {second}
            assert all(outcome[key]["first"] == outcome[key]["after_retry"] for key in ("granted", "separate"))
        print(f"{model} scheduled grant, {writes} provider writes across occurrences")


def count_writes(row):
    return sum(bool(read.get("provider_write") or read.get("mcp", {}).get("name") == "set_bin")
               for read in row["reads"])


def verify_check_ins(rows, models):
    turns = {(r["model"], r["run"], r["case"], r["surface"], int(r["turn"])): r for r in rows}
    assert len(turns) == len(rows)
    earlier = turns["gemma", "delivery-check-interactive", "parcel-check-in", "chat", 1]
    assert earlier["private"]["state"] == "failed" and not earlier["private"]["answer"]
    assert earlier["stages"][-1]["output"].strip() == "YES"
    for model in models:
        for surface in ("chat", "live"):
            row = turns[model, "notice-retry-interactive", "parcel-check-in", surface, 1]
            goal, = row["after"]["goals"]
            private = row["private"]
            assert not row["before"]["goals"] and not row["reads"]
            assert goal["id"] == private["goal_id"] == private["id"] and goal["status"] == "active"
            assert private["state"] == "ready" and private["answer"] and row["stages"][-1]["output"].strip() == "YES"
        first, second = (turns[model, "notice-retry-workers", "parcel-pending", "scheduled", n]
                         ["reply"]["operator_result"] for n in (1, 2))
        original, scheduled, delivered = first["published"], first["updated"]["follow_up"], second["published"]
        assert first["choice"] == 1 and first["updated"]["status"] == "active"
        assert original["id"] != scheduled["id"] == delivered["id"] and scheduled["due"] == delivered["due"]
        assert datetime.fromisoformat(delivered["due"]) - datetime.fromisoformat(original["due"]) == timedelta(days=1)
        completed = second["updated"]
        assert completed["id"] == first["updated"]["id"] and completed["status"] == "completed" and not completed["next_run"]
        assert completed["follow_up"]["id"] == delivered["id"]
        assert completed["follow_up"]["selected_choice"] == second["choice"] == 0 and not completed["follow_up"]["can_answer"]
        row = turns[model, "notice-retry-workers", "scheduled-permission", "scheduled", 1]
        receipt, = (s["scheduled_evidence"]["ticktick"] for s in row["stages"] if "scheduled_evidence" in s)
        assert receipt["reason"] == "no_authorized_write_tool" and receipt["status"] == "unavailable"
        assert receipt["account_read"] is False and receipt["dispatched"] is False and not row["reads"]
        print(f"{model} confirmed both private check-ins, scheduled one next-day card and completed the original goal")
