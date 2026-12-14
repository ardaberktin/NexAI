"""Short-lived, device- and unlock-bound context for the planning model."""
import json
from dataclasses import dataclass
from time import monotonic

from ..conversation_history import RESUME_WINDOW
from ..store import excerpt
from .keys import validate_session
from .state import digest


@dataclass
class Exchange:
    session: str
    expires: float
    messages: tuple


class ChatFollowups:
    def __init__(self):
        self.latest = {}

    def previous(self, device, token, chat_id="main"):
        item = self.latest.get((device, chat_id))
        if token and item and item.expires > monotonic() and item.session == digest(token):
            return item.messages
        return ()

    def forget_chat(self, chat_id):
        self.latest = {key: entry for key, entry in self.latest.items() if key[1] != chat_id}

    def remember(self, device, token, identifier, question, result, *, tools=(), chat_id="main"):
        previous = self.previous(device, token, chat_id)
        if previous and previous[-1].get("private"):
            previous = ()
        metadata = {"sources": result["sources"]} if result.get("sources") else {}
        if tools:
            metadata["selected_tools"] = [tool["name"] for tool in tools]
        self.save(device, token, previous, identifier, question, result["text"], chat_id=chat_id,
                  engine=result["engine"], **metadata)

    def remember_private(self, state, device, token, identifier, question, tools, *, chat_id="main"):
        if not token:
            self.latest.pop((device, chat_id), None)
            return
        with state.transaction() as db:
            validate_session(db, device, token)
            row = db.execute("SELECT answer, sources, cursor, goal_id, choices FROM requests LEFT JOIN citations "
                             "ON requests.id=citations.request_id LEFT JOIN request_recall "
                             "ON requests.id=request_recall.request_id LEFT JOIN request_goals "
                             "ON requests.id=request_goals.request_id LEFT JOIN request_goal_choices "
                             "ON requests.id=request_goal_choices.request_id WHERE requests.id=? "
                             "AND device=? AND state='ready'",
                             (identifier, device)).fetchone()
        if row:
            selected = json.dumps(list(tools), ensure_ascii=False)
            sources = json.loads(row["sources"] or "[]")
            self.save(device, token, self.previous(device, token, chat_id), identifier, question, row["answer"],
                      private=True, chat_id=chat_id,
                      selected=selected, sources=sources, selected_tools=[tool["name"] for tool in tools],
                      goal_id=row["goal_id"],
                      goal_choices=json.loads(row["choices"]) if row["choices"] else None,
                      recall_cursor=json.loads(row["cursor"]) if row["cursor"] else None,
                      engine="calculation" if any(t["name"] == "age" for t in tools) else "private_request")

    def save(self, device, token, previous, identifier, question, response, *, chat_id="main", **metadata):
        self.latest.pop((device, chat_id), None)
        if token:
            messages = (*previous[-6:], {"kind": "question", "text": excerpt(question, 900), "exchange_id": identifier},
                        {"kind": "answer", "text": excerpt(response, 900), **metadata})
            now = monotonic()
            self.latest = {key: item for key, item in self.latest.items() if item.expires > now}
            self.latest[device, chat_id] = Exchange(digest(token), now + RESUME_WINDOW.total_seconds(), messages)
