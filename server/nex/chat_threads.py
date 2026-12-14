"""Account-local chat names and removal of conversation text across both stores."""

from uuid import uuid4

from .workspace_schema import WorkspaceMissing

SCHEMA = """
CREATE TABLE IF NOT EXISTS side_chats(id TEXT PRIMARY KEY, title TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS chat_directory(
    singleton INTEGER PRIMARY KEY CHECK(singleton=1), revision INTEGER NOT NULL, cleared INTEGER NOT NULL
);
INSERT OR IGNORE INTO chat_directory VALUES(1,0,0);
CREATE TABLE IF NOT EXISTS retired_exchanges(id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS hidden_chat_updates(id TEXT PRIMARY KEY);
"""


def directory(db):
    state = db.execute("SELECT revision, cleared FROM chat_directory").fetchone()
    sides = db.execute("SELECT id,title FROM side_chats ORDER BY rowid DESC")
    return dict(state) | {"sides": [dict(row) for row in sides]}


def exists(db, chat_id):
    if chat_id == "main":
        return True
    if not isinstance(chat_id, str):
        return False
    return db.execute("SELECT 1 FROM side_chats WHERE id=?", (chat_id,)).fetchone() is not None


def validate_destination(store, chat_id, session, journal, after_goal_update):
    if chat_id == "main":
        return
    if not session or journal or after_goal_update:
        raise ValueError("Open this side chat in an unlocked workspace.")
    with store.connect() as db:
        if not exists(db, chat_id):
            raise ValueError("This side chat no longer exists.")


def create(store, title):
    if not isinstance(title, str) or not 1 <= len(title.strip()) <= 80:
        raise ValueError("Use a chat name between 1 and 80 characters.")
    chat_id = str(uuid4())
    with store.connect() as db:
        db.execute("INSERT INTO side_chats VALUES(?,?)", (chat_id, title.strip()))
        db.execute("UPDATE chat_directory SET revision=revision+1")
        return {"created": chat_id, "directory": directory(db)}


def remove(store, chat_id):
    # Take the privacy lock first, in the same order as private inbox reconciliation.
    # The attached archive and inbox commit or roll back together. Keep replay IDs
    # so a delayed retry cannot recreate an exchange or run its tools twice.
    with store.privacy.transaction(write=True) as db:
        db.execute("ATTACH DATABASE ? AS archive", (str(store.root / "memory.sqlite"),))
        if not exists(db, chat_id):
            raise WorkspaceMissing("This chat no longer exists.")
        # Requests own their PNGs by cascade. Keep only the image and its original
        # retention clock when removing the conversation that produced it.
        db.execute("""INSERT INTO retained_images(request_id,png,created)
                      SELECT id,png,created FROM requests JOIN generated_images ON request_id=id
                      WHERE state IN ('ready','failed') AND COALESCE(json_extract(payload,'$.chat_id'),'main')=?""",
                   (chat_id,))
        db.execute("DELETE FROM requests WHERE COALESCE(json_extract(payload,'$.chat_id'),'main')=?", (chat_id,))
        db.execute("""INSERT OR IGNORE INTO retired_exchanges
                      SELECT substr(id,3) FROM memory WHERE kind='question' AND id LIKE 'q-%' AND chat_id=?""",
                   (chat_id,))
        db.execute("""DELETE FROM personal_events WHERE kind='dialogue' AND id IN
                      (SELECT id FROM memory WHERE kind='question' AND chat_id=?)""", (chat_id,))
        db.execute("""DELETE FROM public_chat WHERE id IN
                      (SELECT substr(id,3) FROM memory WHERE kind='question' AND chat_id=?)""", (chat_id,))
        db.execute("DELETE FROM memory WHERE kind IN ('question','answer') AND chat_id=?", (chat_id,))
        if chat_id == "main":
            hide_main_cards(db)
        else:
            db.execute("DELETE FROM side_chats WHERE id=?", (chat_id,))
        db.execute("UPDATE chat_directory SET revision=revision+1,cleared=cleared+?", (chat_id == "main",))
        return {"directory": directory(db)}


def hide_main_cards(db):
    # Older voice questions use the recording itself. Goal cards are projections
    # of durable activity, including files and follow-ups. Retire only their IDs.
    db.execute("""INSERT OR IGNORE INTO retired_exchanges
                  SELECT id FROM recordings WHERE reply IS NOT NULL AND (mode='voice' OR wake=1)""")
    db.execute("INSERT OR IGNORE INTO hidden_chat_updates SELECT id FROM goal_activity WHERE artifact=1")
    db.execute("""INSERT OR IGNORE INTO hidden_chat_updates
                  SELECT 'notice-'||follow_up_id FROM goal_follow_up_notices WHERE text IS NOT NULL""")


def change(api, device, problem):
    if device not in ("mac", "iphone"):
        raise problem(403, "Manage chats in an unlocked Nex app.")
    data = api.object(1024)
    action, chat_id = data.get("action"), data.get("chat_id")
    if action == "create":
        return create(api.app.store, data.get("title"))
    if not ((action == "clear" and chat_id == "main") or
            (action == "delete" and isinstance(chat_id, str) and chat_id != "main")):
        raise ValueError("Clear the main chat or delete a side chat.")
    if not api.app.chat_slot.acquire(blocking=False):
        raise problem(429, "Nex is answering a question. Try again shortly.")
    try:
        result = remove(api.app.store, chat_id)
        api.app.chat_followups.forget_chat(chat_id)
        return result
    finally:
        api.app.chat_slot.release()
