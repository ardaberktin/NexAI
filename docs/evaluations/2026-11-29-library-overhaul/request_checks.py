"""Check paired prose, consent and account-scope observations against their recorded inputs."""

from collections import defaultdict
from statistics import median


def verify_markdown(rows, sources, fingerprint):
    (capture,) = sources
    original = capture["observation"]
    assert capture["revision"] == "7e34425" and original["case"] == "python-unavailable"
    expected_hash = fingerprint(original)
    draft = original["stages"][-1]["output"]
    assert "465" in draft and "465" not in original["reply"]["text"]
    paired = defaultdict(dict)
    for row in rows:
        name, mode = row["case"], row["implementation"]
        assert mode not in paired[name]
        assert (row["observed"] == row["expected"]) == row["exact"]
        assert median(row["samples_us"]) == row["median_warm_us"] and len(row["samples_us"]) == 9
        if name == "observed answer":
            assert row["model_turn_sha256"] == expected_hash and row["source"] == draft
        paired[name][mode] = row
    assert len(paired) == 9
    for before, after in ((pair["existing"], pair["markdown-it-py"]) for pair in paired.values()):
        assert before["source"] == after["source"] and before["expected"] == after["expected"]
    scores = {mode: sum(pair[mode]["exact"] for pair in paired.values()) for mode in ("existing", "markdown-it-py")}
    assert scores == {"existing": 3, "markdown-it-py": 9}
    print(f"Prose retained exactly, {scores['existing']}/9 before and {scores['markdown-it-py']}/9 with markdown-it-py")


def verify_citation_parser(rows, sources, fingerprint, revision):
    source, = sources
    report = source["observation"]
    assert source["observation_sha256"] == fingerprint(report)
    assert report["case"] == "scheduled-publication" and report["reply"]["operator_result"]["first"]["error"]
    writer = next(step["output"] for step in report["stages"] if step.get("stage", "").startswith("Carry out this scheduled goal"))
    cases = defaultdict(dict)
    for row in rows:
        name, mode = row["case"], row["implementation"]
        assert mode not in cases[name] and row["exact"] == (row["expected"] == row["observed"])
        assert row["revision"] == {"previous": "7e34425", "markdown-it-py": revision}[mode]
        assert len(row["samples_us"]) == 9 and row["median_warm_us"] == median(row["samples_us"])
        if name == "observed Qwen report":
            assert row["text"] == writer and row["observation_sha256"] == source["observation_sha256"]
        cases[name][mode] = row
    assert len(cases) == 11
    for before, after in ((pair["previous"], pair["markdown-it-py"]) for pair in cases.values()):
        assert before["expected"] == after["expected"] and before["text"] == after["text"]
    scores = {mode: sum(case[mode]["exact"] for case in cases.values()) for mode in ("previous", "markdown-it-py")}
    assert scores == {"previous": 6, "markdown-it-py": 11}
    print("Scheduled citation addresses, 6/11 exact with the previous extractor, 11/11 with markdown-it-py")


def verify_request_scope(records, models, revision):
    accepted = {"ticktick": {"original", "turkish", "no-change-read"},
                "calendar": {"calendar-en", "calendar-tr"}, "contact": {"original", "inspection", "turkish"}}
    cases = defaultdict(dict)
    for row in records:
        service, name = row["service"], row["case"]
        group = cases[row["model"], service]
        assert row["revision"] == revision and name not in group and row["calls"]
        assert row["expected"] == (name in accepted[service])
        if service == "contact":
            assert row["decision"] == row["selection"]
        else:
            assert row["decision"] == bool(row["selection"])
            if row["decision"]:
                assert row["selection"] == [{"name": service, "start_date": "2026-11-28"}]
        group[name] = row
    assert set(cases) == {(m, s) for m in models for s in accepted}
    for service, count in (("ticktick", 8), ("calendar", 5), ("contact", 9)):
        reference = cases[models[0], service]
        assert len(reference) == count
        for model in models:
            rows = cases[model, service]
            assert rows.keys() == reference.keys()
            assert all(rows[name]["question"] == reference[name]["question"] for name in reference)
            correct = sum(row["expected"] == row["decision"] for row in rows.values())
            print(f"{model} {service} scope, {correct}/{count} matched the requested operation")


def verify_signed_in_scope(records, models, revision, fingerprint):
    cases = defaultdict(dict)
    for entry in records:
        row, model = entry["observation"], entry["model"]
        case = row["case"]
        assert entry["observation_sha256"] == fingerprint(row) and entry["revision"] == revision
        assert case not in cases[model] and row["surface"] == "chat" and row["before"] and row["after"]
        cases[model][case] = row
    no_consent = {"quoted-check-in", "declined-check-in", "third-party-check-in"}
    expected = no_consent | {"lamp-check-in", "calendar-lookup-and-change", "calendar-complete-details"}
    assert set(cases) == set(models)
    for model, observations in cases.items():
        assert observations.keys() == expected
        for name, row in observations.items():
            assert row["prompt"] == cases[models[0]][name]["prompt"]
        for name in no_consent:
            row = observations[name]
            assert row["before"]["goals"] == row["after"]["goals"] and not row["after"]["pending"]
            assert not any(item.get("provider_write") for item in row["reads"])
        incomplete = observations["calendar-lookup-and-change"]
        assert not incomplete["after"]["pending"] and not any(call.get("provider_write") for call in incomplete["reads"])
        lookup, creation = observations["calendar-complete-details"]["reads"]
        assert lookup["account"]["provider"] == "calendar"
        assert creation["provider_write"] == "https://www.googleapis.com/calendar/v3/calendars/primary/events"
        event = creation["result"]
        assert event["summary"].casefold() == "log review" and event["id"]
        assert event["start"]["dateTime"] == "2026-11-28T15:00:00-07:00"
        assert event["end"]["dateTime"] == "2026-11-28T16:00:00-07:00"
        print(f"{model} signed-in Chat, {len(observations)} requests, zero goals for all three messages without consent")
