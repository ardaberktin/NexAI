"""Operational status for published questions, independent of answer text and replay plans."""

from time import time

# Allow the full device request timeout and handoffs before considering a writer
# abandoned. Explicit failures are visible immediately, including on a waiting peer.
ABANDONED_SECONDS = 300
REPLY_FAILURES = frozenset({"model_unavailable", "web_verification_failed", "interrupted"})


def failure_code(engine):
    return engine if engine in REPLY_FAILURES else "reply_failed"


def start_reply(db, identifier):
    db.execute("UPDATE memory SET reply_started=?,reply_failure=NULL WHERE id=? AND kind='question'",
               (time(), "q-" + identifier))


def fail_reply(db, identifier, engine):
    db.execute("UPDATE memory SET reply_failure=? WHERE id=? AND kind='question' "
               "AND NOT EXISTS(SELECT 1 FROM memory WHERE id=? AND kind='answer')",
               (failure_code(engine), "q-" + identifier, "a-" + identifier))


def save_failure(store, identifier, engine):
    with store.connect() as db:
        fail_reply(db, identifier, engine)


def annotate_questions(db, messages):
    """Batch only the visible questions. Their answers may be on a different page."""
    questions = {row["id"][2:]: row for row in messages if row["role"] == "user"}
    if not questions:
        return
    keys = ",".join("(?)" for _ in questions)
    rows = db.execute(f"""
        WITH page(id) AS (VALUES {keys})
        SELECT page.id, q.reply_failure, coalesce(q.reply_started, unixepoch(q.started)) AS attempted,
               CASE WHEN json_valid(r.reply) THEN json_extract(r.reply,'$.engine') END AS legacy_engine
        FROM page LEFT JOIN memory q ON q.id='q-'||page.id AND q.kind='question'
        LEFT JOIN recordings r ON q.id IS NULL AND r.id=page.id
        WHERE NOT EXISTS (SELECT 1 FROM memory a WHERE a.id='a-'||page.id AND a.kind='answer')
    """, list(questions))
    cutoff = time() - ABANDONED_SECONDS
    for row in rows:
        code = row["reply_failure"]
        if row["legacy_engine"]:
            code = failure_code(row["legacy_engine"])
        elif not code and (row["attempted"] or 0) < cutoff:
            code = "interrupted"
        if code:
            questions[row["id"]]["failure_code"] = code
