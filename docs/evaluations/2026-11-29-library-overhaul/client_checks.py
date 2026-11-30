"""Match visible Apple client results to the exact model turn that supplied the data."""

from collections import Counter

MATRIX_CHECKS = {
    "goals-pdf-deferred": "Goal attachment", "scheduled-publication": "Goal attachment",
    "parcel-check-in": "Goal check-in", "parcel-pending": "Goal follow-up",
    "pdf-research": "Chat attachment", "pdf-supplied": "Chat attachment",
    "web-news": "Chat citation", "workspace-feed": "Feed bookmark",
    "workspace-briefing": "Daybook source", "failure-compose": "Chat retry",
    "privacy-isolation": "Chat privacy", "privacy-standard": "Chat privacy", "privacy-public-query": "Chat privacy",
}


def verified_checks(samples):
    opened = {(s["model"], s["source_run"], s["goal_id"]) for s in samples if s["check"] == "Goal attachment"}
    return {(s["source_sha256"], s["check"]) for s in samples
            if s["check"] != "Scheduled PDF" or (s["model"], s["source_run"], s["goal_id"]) in opened}


def client_status(criteria, digest, checks):
    if not criteria["client_ui_check"]:
        return ""
    required = MATRIX_CHECKS.get(criteria["case"])
    if criteria["case"] == "goals-pdf-deferred" and str(criteria["turn"]) == "1":
        required = "Scheduled PDF"
    return "verified" if (digest, required) in checks else "pending"


def verify_native_clients(samples, sources, fingerprint):
    originals = {}
    for source in sources:
        raw = source["observation"]
        key = source["model"], source["run"], raw["case"], raw["surface"], str(raw["turn"])
        assert key not in originals
        originals[key] = raw
    checked = set()
    for sample in samples:
        key = sample["model"], sample["source_run"], sample["case"], sample["surface"], sample["turn"]
        kind = sample["check"]
        assert (key, kind) not in checked, (key, kind)
        checked.add((key, kind))
        original = originals[key]
        assert fingerprint(original) == sample["source_sha256"]
        if kind == "PDF viewer":
            verify_pdf(sample, original)
        elif kind == "Feed bookmark":
            verify_feed(sample, original["reply"]["operator_result"])
        elif kind in {"Chat attachment", "Chat citation"}:
            verify_chat_origin(sample, original)
        elif kind in {"Goal attachment", "Goal check-in", "Scheduled PDF"}:
            verify_goal_navigation(sample, original)
        elif kind == "Daybook source":
            verify_daybook(sample, original["reply"]["operator_result"])
        elif kind in {"Chat privacy", "Chat retry"}:
            verify_chat_state(sample, original)
        else:
            assert kind == "Goal follow-up"
            verify_follow_up(sample, original["reply"]["operator_result"])
    assert {key for key, _ in checked} == originals.keys()
    for model in ("qwen", "gemma"):
        counts = Counter(row["check"] for row in samples if row["model"] == model)
        assert {"PDF viewer", "Feed bookmark", "Goal follow-up"} <= counts.keys()
        print(f"{model} native client observations, {dict(counts)}")


def verify_pdf(sample, original):
    artifact, = (item for item in original["after"]["files"] if item["id"] == sample["id"])
    assert sample["card_pressed"] and sample["archive_reads"] >= 1 and sample["page_text_matches"]
    assert sample["pages"] == sample["expected_pages"] == artifact["page_count"] and sample["pages"] > 0
    assert len(bytes.fromhex(sample["document_sha256"])) == 32
    recorded = "".join("".join(artifact["extracted_text"]).split())
    assert recorded and recorded == "".join(sample["visible_text"].split())


def verify_chat_origin(sample, original):
    assert original["surface"] == sample["surface"] and sample["message_id"] == "a-" + sample["exchange"]
    if sample["check"] == "Chat citation":
        answer = original["reply"]
        assert sample["message_id"] in original["after"]["public_ids"] and sample["response"] == answer["text"]
        assert sample["source_reads"] == [sample["id"]] and sample["id"] in answer["sources"]
        web, = (step["tool_results"]["web"] for step in original["stages"] if "web" in step.get("tool_results", {}))
        page = web["data"][web["sources"].index(sample["id"])]
        assert sample["visible_url"] == page["url"] and sample["visible_excerpt"] == page["excerpt"]
    else:
        receipt = original["private"]
        assert receipt["state"] == "ready" and receipt["id"] == sample["exchange"] and receipt["answer"] == sample["response"]
        assert sample["id"] == receipt["pdf_attachment"]["id"] and set(sample["pdf_reads"]) == {sample["id"]}
        artifact, = (item for item in original["after"]["files"] if item["id"] == sample["id"])
        assert sample["pages"] == artifact["page_count"] and len(bytes.fromhex(sample["document_sha256"])) == 32
        assert "".join("".join(artifact["extracted_text"]).split()) == "".join(sample["visible_text"].split())


def verify_feed(sample, edition):
    story, = (item for item in edition["stories"] if item["id"] == sample["story_id"])
    assert sample["title_link"] == sample["source_link"] == sample["url"] == story["url"]
    assert sample["save_calls"] == 1 and sample["saved_on_reopen"]
    assert sample["initial_requests"] == ["GET /v1/workspace/feed", "PUT /v1/workspace/feed/saved"]
    assert sample["reopen_requests"] == ["GET /v1/workspace/feed"]


def verify_goal_navigation(sample, original):
    goal_id = sample["goal_id"]
    goal, = (item for item in original["after"]["goals"] if item["id"] == goal_id)
    assert goal["title"] == sample["goal_title"]
    requests = ["list", f"goal-{goal_id}"]
    if sample["check"] == "Goal check-in":
        card, = (item for item in original["follow_ups"] if item["id"] == sample["follow_up_id"])
        assert card["question"] and sample["question"] == card["question"]
    elif sample["check"] == "Scheduled PDF":
        assert str(original["turn"]) == "1" and goal["status"] == "active"
        assert sample["empty_artifacts"] and not original["after"]["files"]
        assert sample["next_run"] == goal["next_run"] and sample["next_run"]
        requests.append(f"artifacts-{goal_id}")
    else:
        file_id = sample["id"]
        artifact, = (item for item in original["after"]["files"] if item["id"] == file_id)
        assert artifact["goal_id"] == goal_id and artifact["kind"] == "pdf"
        assert 0 < sample["pages"] == artifact["page_count"] and len(bytes.fromhex(sample["document_sha256"])) == 32
        assert "".join(sample["visible_text"].split()) == "".join("".join(artifact["extracted_text"]).split())
        requests.extend((f"artifacts-{goal_id}", f"pdf-{file_id}"))
    assert sample["requests"] == requests


def verify_daybook(sample, result):
    briefing = result["briefing"]
    assert sample["summary"] == briefing["summary"] and sample["id"] in result["source_ids"]
    assert any(item["source"] == sample["id"] and item["text"] == sample["highlight"] for item in briefing["highlights"])
    assert sample["day"] == "2026-11-26" and sample["requests"] == ["day-" + sample["day"], "source-" + sample["id"]]
    assert sample["visible_transcript"] == "We agreed to set aside 240 dollars for the amber lens."


def verify_chat_state(sample, original):
    receipt = original.get("private") or {}
    identifier = sample["id"]
    assert sample["public_ids"] == sorted(original["after"]["public_ids"])
    assert sample["working_visible"]
    if receipt:
        assert receipt["id"] == identifier and receipt["state"] == "ready"
        assert sample["visible_answer"] == receipt["answer"] and "a-" + identifier not in sample["public_ids"]
    else:
        assert sample["visible_answer"] == original["reply"]["text"] and "a-" + identifier in sample["public_ids"]
    standard = sample["case"] in {"privacy-standard", "privacy-public-query"} and sample["turn"] == "2"
    request = {"id": identifier, "access": "standard" if standard else "automatic"}
    if sample["check"] == "Chat retry":
        assert sample["requests"] == [request, request] and sample["error_visible"] and sample["loss_injected_at_client"]
        assert any(stage.get("fault") for stage in original["stages"])
        assert [call["request_id"] for call in original["reads"] if "request_id" in call] == [identifier, identifier]
        assert len(original["after"]["goals"]) == 1
    else:
        assert sample["requests"] == [request]
        if sample["case"] == "privacy-isolation":
            assert sample["signed_out_ids"] == []


def verify_follow_up(sample, result):
    card = result["published"]
    choice = result["choice"]
    assert card["can_answer"] and card["id"] == sample["follow_up_id"] and card["choices"] == sample["choices"]
    assert sample["index"] == sample["stored_choice"] == choice
    assert sample["displayed_receipt"] == card["choices"][choice]
    assert sample["goal_id"] == result["updated"]["id"]
    assert sample["requests"] == [f'POST /v1/workspace/goals/{sample["goal_id"]}/follow-ups']
