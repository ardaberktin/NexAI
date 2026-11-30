"""Match visible Apple client results to the exact model turn that supplied the data."""

from collections import Counter


def verify_native_clients(samples, sources, fingerprint):
    originals = {}
    for source in sources:
        raw = source["observation"]
        key = source["model"], source["run"], raw["case"], str(raw["turn"])
        assert key not in originals
        originals[key] = raw
    checked = set()
    for sample in samples:
        key = sample["model"], sample["source_run"], sample["case"], sample["turn"]
        assert key not in checked, key
        checked.add(key)
        original = originals[key]
        assert fingerprint(original) == sample["source_sha256"]
        kind = sample["check"]
        if kind == "PDF viewer":
            verify_pdf(sample, original)
        elif kind == "Feed bookmark":
            verify_feed(sample, original["reply"]["operator_result"])
        else:
            assert kind == "Goal follow-up"
            verify_follow_up(sample, original["reply"]["operator_result"])
    assert checked == originals.keys()
    for model in ("qwen", "gemma"):
        counts = Counter(row["check"] for row in samples if row["model"] == model)
        assert set(counts) == {"PDF viewer", "Feed bookmark", "Goal follow-up"}
        print(f"{model} native client observations, {dict(counts)}")


def verify_pdf(sample, original):
    artifact, = (item for item in original["after"]["files"] if item["id"] == sample["id"])
    assert sample["card_pressed"] and sample["archive_reads"] >= 1 and sample["page_text_matches"]
    assert sample["pages"] == sample["expected_pages"] == artifact["page_count"] and sample["pages"] > 0
    assert len(bytes.fromhex(sample["document_sha256"])) == 32
    recorded = "".join("".join(artifact["extracted_text"]).split())
    assert recorded and recorded == "".join(sample["visible_text"].split())


def verify_feed(sample, edition):
    story, = (item for item in edition["stories"] if item["id"] == sample["story_id"])
    assert sample["title_link"] == sample["source_link"] == sample["url"] == story["url"]
    assert sample["save_calls"] == 1 and sample["saved_on_reopen"]
    assert sample["initial_requests"] == ["GET /v1/workspace/feed", "PUT /v1/workspace/feed/saved"]
    assert sample["reopen_requests"] == ["GET /v1/workspace/feed"]


def verify_follow_up(sample, result):
    card = result["published"]
    choice = result["choice"]
    assert card["can_answer"] and card["id"] == sample["follow_up_id"] and card["choices"] == sample["choices"]
    assert sample["index"] == sample["stored_choice"] == choice
    assert sample["displayed_receipt"] == card["choices"][choice]
    assert sample["goal_id"] == result["updated"]["id"]
    assert sample["requests"] == [f'POST /v1/workspace/goals/{sample["goal_id"]}/follow-ups']
