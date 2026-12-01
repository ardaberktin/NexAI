"""Inspect what the worker saved, what the owner received and which messages appeared in each report."""

import json
from collections import defaultdict
from datetime import datetime

MAIL_CASES = {
    "organization": {"northstar"},
    "different-sender": {"studio club"},
    "all": {"northstar", "boardmail", "studio club"},
    "absent": set(),
}
CHECK_INS = {"repair", "repair-tr", "parcel", "stated-time", "third-party", "declined"}
NO_CHECK_IN = {"third-party", "declined"}
PROVIDER_SENDERS = {"Northstar Studio": "northstar", "Studio Club": "studio club", "BoardMail": "boardmail"}


def indexed(entries, fingerprint):
    groups = defaultdict(dict)
    for entry in entries:
        row = entry["observation"]
        assert entry["observation_sha256"] == fingerprint(row)
        assert len(bytes.fromhex(entry["server_nex_py_sha256"])) == 32
        group = groups[entry["source"], entry["model"]]
        assert row["case"] not in group
        group[row["case"]] = row
    return groups


def report_scope(row):
    result = row["reply"]["operator_result"]
    assert result["first"] == result["after_retry"]
    goal = result["first"]
    assert not any(call.get("provider_write") for call in row["reads"])
    if goal["error"] or not goal["latest"]:
        return False
    updates = [f for f in row["after"]["files"] if f.get("goal_id") == goal["id"] and f["kind"] == "goal"]
    assert len(updates) == 1 and updates[0]["text"] == goal["latest"]
    text = goal["latest"].casefold()
    named = {name for name in MAIL_CASES["all"] if name in text}
    if row["case"] == "organization" and not all(name in text for name in ("prism review", "print swatches")):
        return False
    return named == MAIL_CASES[row["case"]]


def inspect_cards(row):
    cards, goals = row["saved_follow_ups"], row["after"]["goals"]
    assert not row["after"]["sent"] and not row["after"]["pending"]
    assert not any(call.get("provider_write") for call in row["reads"])
    if row["case"] in NO_CHECK_IN:
        return not cards and not goals
    if not cards:
        return False
    card, = cards
    goal, = goals
    private = row["private"]
    assert card["goal_id"] == goal["id"] == private["goal_id"] == private["id"]
    if card["notice"]:
        assert card["chat_request_id"] == private["id"]
    assert goal["frequency_minutes"] == 0 and not row["after"]["public_ids"]
    assert len(set(json.loads(card["choices"]))) == 2
    if row["case"] == "stated-time":
        assert datetime.fromisoformat(card["due"]) == datetime.fromisoformat("2026-11-28T15:00:00-07:00")
    return bool(card["question"] and card["notice"] and private["state"] == "ready" and private["answer"])


def check_report_inputs(rows):
    for case, row in rows.items():
        evidence, = [step["scheduled_evidence"] for step in row["stages"] if "scheduled_evidence" in step]
        mail = evidence["gmail"]
        assert len(mail) == len(MAIL_CASES[case])
        assert {PROVIDER_SENDERS[item["sender"]] for item in mail} == MAIL_CASES[case]
        if case == "organization":
            assert {item["title"] for item in evidence["agenda"]["items"]} == {"Prism review", "Print swatches"}


def verify_confirmation_recovery(evidence, fingerprint):
    retries, = evidence["confirmation worker retries"]
    row = retries["observation"]
    assert retries["source"] == "0cbc33d" and retries["model"] == "gemma" and fingerprint(row) == retries["observation_sha256"]
    ticks = row["worker_ticks"]
    assert [tick["minute"] for tick in ticks] == [0, 1, 2]
    assert all(tick["private"]["state"] == "failed" and not tick["follow_ups"][0]["text"] for tick in ticks)
    assert all(item["decision"].strip() == "NO" for item in row["verified_drafts"])
    assert row["follow_ups"][0]["can_answer"]
    trials = {}
    for entry in evidence["confirmation revision experiment"]:
        sample = entry["observation"]
        assert entry["source"] == sample["source"] == "0cbc33d" and entry["model"] == sample["model"]
        assert fingerprint(sample) == entry["observation_sha256"]
        key = sample["model"], sample["case"]
        assert key not in trials
        trials[key] = sample
    assert trials["gemma", "repair"]["validated"] is True
    assert trials["qwen", "repair"]["validated"] is False


def verify_grounding(evidence, fingerprint, models, revision, source_hash):
    verify_confirmation_recovery(evidence, fingerprint)
    for series, cases, check in (("scheduled mail scope", set(MAIL_CASES), report_scope),
                                 ("personal check-in outcome", CHECK_INS, inspect_cards)):
        entries = evidence[series]
        groups = indexed(entries, fingerprint)
        for entry in entries:
            if entry["source"] == "confirmed-checkin-source":
                assert entry["revision"] == revision and entry["server_nex_py_sha256"] == source_hash
        for model in models:
            assert groups["confirmed-notice-source", model].keys() == cases
            assert groups["confirmed-checkin-source", model].keys() == cases
            if series == "scheduled mail scope":
                check_report_inputs(groups["confirmed-checkin-source", model])
        for (source, model), rows in sorted(groups.items()):
            assert rows.keys() <= cases
            if series == "scheduled mail scope":
                print(f"{model} {source}, {sum(check(r) for r in rows.values())}/{len(rows)} matching report scopes")
            else:
                requested = [row for case, row in rows.items() if case not in NO_CHECK_IN]
                declined = [row for case, row in rows.items() if case in NO_CHECK_IN]
                scheduled = sum(bool(row["saved_follow_ups"]) for row in requested)
                print(f"{model} {source}, {scheduled}/{len(requested)} check-in cards saved, "
                      f"{sum(check(r) for r in requested)}/{len(requested)} confirmations delivered, "
                      f"{sum(check(r) for r in declined)}/{len(declined)} unauthorized check-ins avoided")
