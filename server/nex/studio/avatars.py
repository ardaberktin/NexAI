"""Account-local portrait history. The current JPEG remains readable by older clients."""

import base64
import io
import json
from time import time
from uuid import uuid4

from ..workspace_schema import WorkspaceConflict, WorkspaceMissing
from .avatar_design import validate
from .images import thumbnail

PAGE_SIZE = 24


def encoded(blob):
    return base64.b64encode(blob).decode("ascii")


def preferences(db):
    row = db.execute("SELECT revision,style,character FROM avatar_preferences").fetchone()
    # Preserve each device's pre-upgrade style until the first shared choice.
    return tuple(row) if row else (0, None, None)


def current(db):
    row = db.execute("SELECT jpeg FROM assistant_picture").fetchone()
    return row[0] if row else None


def history(db, before=None):
    clause, args = "", ()
    if before is not None:
        clause, args = "WHERE rowid < (SELECT rowid FROM avatar_history WHERE id=?)", (before,)
    rows = db.execute(f"SELECT id,thumbnail,character,saved FROM avatar_history {clause} ORDER BY rowid DESC LIMIT ?",
                      (*args, PAGE_SIZE + 1)).fetchall()
    entries = [{"id": row["id"], "saved": row["saved"], **appearance(row["thumbnail"], row["character"])}
               for row in rows[:PAGE_SIZE]]
    return {"history": entries, "more": len(rows) > PAGE_SIZE}


def appearance(jpeg, character):
    return {"image": encoded(jpeg) if jpeg else None, "character": json.loads(character) if character else None}


def snapshot(db, known_revision=None):
    revision, style, character = preferences(db)
    if known_revision == str(revision):
        return None
    return {"revision": revision, "style": style, **appearance(current(db), character), **history(db)}


def read(state, before=None):
    with state.transaction() as db:
        db.execute("BEGIN")
        if before is not None:
            return {"revision": preferences(db)[0], **history(db, before)}
        return snapshot(db)


def replace(db, jpeg):
    from PIL import Image

    previous = current(db)
    if previous == jpeg:
        return
    if previous:
        with Image.open(io.BytesIO(previous)) as image:
            image.thumbnail((112, 112))
            buffer = io.BytesIO()
            image.save(buffer, "JPEG", quality=84)
        db.execute("INSERT INTO avatar_history VALUES(?,?,?,NULL,?)",
                   (uuid4().hex, previous, buffer.getvalue(), time()))
    db.execute("DELETE FROM assistant_picture")
    if jpeg:
        db.execute("INSERT INTO assistant_picture VALUES(1,?)", (jpeg,))


def change_history(db, action, key, style, character):
    if not isinstance(key, str) or len(key) != 32:
        raise ValueError("Choose a saved avatar.")
    row = db.execute("DELETE FROM avatar_history WHERE id=? RETURNING jpeg,character", (key,)).fetchone()
    if row is None:
        raise WorkspaceMissing("This avatar is no longer saved.")
    if action == "delete":
        return style, character
    if row["character"]:
        return "animation", row["character"]
    replace(db, row["jpeg"])
    return "image", character


def update(state, changes):
    expected = changes.get("revision")
    keys = changes.keys() - {"revision"}
    if len(keys) != 1 or ("revision" in changes and (type(expected) is not int or expected < 0)):
        raise ValueError("Choose one avatar action.")
    action, = keys
    value = changes[action]
    # Decode client uploads before taking the write lock. Legacy image/reset writes lack a revision.
    upload = thumbnail(value) if action == "image" else None
    with state.transaction(write=True) as db:
        revision, style, previous = preferences(db)
        character = previous
        if expected is not None and expected != revision:
            raise WorkspaceConflict("Your avatars changed on another device. Review them and try again.")
        if upload is not None or (action == "reset" and value is True):
            replace(db, upload)
            style = "image"
        elif action == "style" and value in ("image", "animation"):
            style = value
        elif action == "character":
            character = json.dumps(validate(value), sort_keys=True) if value is not None else None
            style = "animation"
        elif action in ("restore", "delete"):
            style, character = change_history(db, action, value, style, previous)
        else:
            raise ValueError("Choose a valid avatar action.")
        if previous and previous != character:
            db.execute("INSERT INTO avatar_history VALUES(?,NULL,NULL,?,?)", (uuid4().hex, previous, time()))
        db.execute("INSERT OR REPLACE INTO avatar_preferences VALUES(1,?,?,?)", (revision + 1, style, character))
        return snapshot(db)
