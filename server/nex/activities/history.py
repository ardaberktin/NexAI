"""Owner corrections, explicit habit confirmation and retention of inferred evidence."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from ..daybook_schedule import schedule_recordings
from ..pages import visibility
from ..personal_files import safe_line
from ..recall_dates import time_key, time_zone
from ..workspace_features import require
from .food import serving
from .recognition import TITLES
from .schema import interval


def invalidate(db, start, end):
    """Invalidate cached summaries in every timezone where this observation was visible."""
    for row in db.execute("SELECT DISTINCT zone FROM daybook_reports").fetchall():
        tz = time_zone(row["zone"])
        db.execute(
            "UPDATE daybook_reports SET due=?,briefing=NULL,version=version+1 WHERE zone=? AND day BETWEEN ? AND ?",
            (time_key(datetime.now(UTC)), row["zone"], start.astimezone(tz).date().isoformat(),
             end.astimezone(tz).date().isoformat()),
        )
    db.execute("DELETE FROM daybook_batches")
    db.execute("DELETE FROM workspace_ideas")
    db.execute("DELETE FROM activity_review")
    db.execute("DELETE FROM activity_speech")
    db.execute("UPDATE activity_policy SET revision=revision+1,last_text=NULL,pending=NULL,expires=NULL,"
               "prompt=NULL,suggestion=NULL")
    visibility.disable(db, "activities")


def unique_id(value):
    if not isinstance(value, str) or str(UUID(value)) != value:
        raise ValueError("Choose a valid observation.")
    return value


def save_habit(store, data):
    if data.get("confirmed") is not True:
        raise ValueError("Confirm this entry before saving.")
    identifier = unique_id(data.get("id"))
    title, detail = safe_line(data.get("title"), 64), safe_line(data.get("detail"), 320)
    observed = datetime.fromisoformat(data["started"]) if isinstance(data.get("started"), str) else None
    if not title or not observed or not observed.tzinfo or observed > datetime.now(UTC) + timedelta(minutes=1):
        raise ValueError("Choose a habit and a time in the past.")
    zone = time_zone(data.get("zone", "UTC")).key
    start = time_key(observed)
    values = (identifier, start, title, detail, *serving(store, data))
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        require(db, "activities")
        if not db.execute("INSERT OR IGNORE INTO activity_received VALUES(?,?)",
                          ("habit:" + identifier, "")).rowcount:
            existing = db.execute("SELECT * FROM activity_habits WHERE id=?", (identifier,)).fetchone()
            if not existing or tuple(existing) != values:
                raise ValueError("This entry has changed.")
            return
        db.execute("INSERT INTO activity_habits VALUES(?,?,?,?,?,?,?)", values)
        schedule_recordings(db, [{"started": start, "duration": 0, "time_zone": zone}])


def delete_habit(store, data):
    identifier = unique_id(data.get("id"))
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        require(db, "activities")
        removed = db.execute("DELETE FROM activity_habits WHERE id=? RETURNING started", (identifier,)).fetchone()
        if removed:
            stamp = datetime.fromisoformat(removed["started"])
            invalidate(db, stamp, stamp)


def _edit_one(db, identifier, category, title):
    row = db.execute("SELECT * FROM activity_samples WHERE id=?", (identifier,)).fetchone()
    if row:
        if category:
            db.execute("UPDATE activity_samples SET category=?,title=?,confidence='Corrected',detail='',corrected=1 "
                       "WHERE id=?", (category, title, identifier))
        else:
            db.execute("DELETE FROM activity_samples WHERE id=?", (identifier,))
        return datetime.fromisoformat(row["started"]), datetime.fromisoformat(row["ended"])
    row = db.execute("SELECT r.started,r.duration,r.device FROM recordings r JOIN activity_clips a "
                     "ON a.recording_id=r.id WHERE r.id=?", (identifier,)).fetchone()
    if not row:
        raise ValueError("This observation is no longer available.")
    start, end = interval(row)
    # Recognition and subsequent transcript updates must not overwrite manual edits.
    db.execute("DELETE FROM activity_clips WHERE recording_id=?", (identifier,))
    if category:
        db.execute("INSERT INTO activity_samples VALUES(?,?,'','Recording',?,?,?,?,'','Corrected',1)",
                   (identifier, row["device"], time_key(start), time_key(end), category, title))
    return start, end


def edit(store, data):
    identifiers = data.get("ids")
    if not isinstance(identifiers, list) or not 1 <= len(identifiers) <= 18000:
        raise ValueError("Select observations to change.")
    category, title = None, None
    if data.get("action") == "correct":
        category = data.get("category")
        if not isinstance(category, str) or category not in TITLES:
            raise ValueError("Choose an activity.")
        title = safe_line(data.get("title"), 60) if category == "other" else TITLES[category]
        if not title:
            raise ValueError("Enter a correction.")
    elif data.get("action") != "delete":
        raise ValueError("Choose a correction or deletion.")
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        require(db, "activities")
        spans = [_edit_one(db, unique_id(key), category, title) for key in identifiers]
        invalidate(db, min(a for a, _ in spans), max(b for _, b in spans))


def expire(db, at, days):
    cutoff = time_key(at - timedelta(days=days))
    db.execute("DELETE FROM activity_received WHERE observed<? AND identifier NOT LIKE 'habit:%'", (cutoff,))
    # Preserve legacy audio assessments predating the new retention policy, along with the raw archive.
    installed = db.execute("SELECT installed FROM activity_history_start").fetchone()[0]
    removed = db.execute("DELETE FROM activity_samples WHERE ended<? RETURNING started", (cutoff,)).fetchall()
    removed.extend(db.execute("DELETE FROM activity_clips WHERE started>=? AND started<? RETURNING started",
                              (installed, cutoff)).fetchall())
    if removed:
        invalidate(db, datetime.fromisoformat(min(row[0] for row in removed)),
                   datetime.fromisoformat(cutoff) + timedelta(seconds=65))
    db.execute("UPDATE activity_policy SET last_text=NULL WHERE last_delivery<?",
               (time_key(at - timedelta(hours=12)),))
    db.execute("UPDATE activity_policy SET pending=NULL,prompt=NULL,expires=NULL,suggestion=NULL WHERE expires<?",
               (time_key(at),))
