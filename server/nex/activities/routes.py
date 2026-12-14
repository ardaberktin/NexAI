"""Additional read and owner-confirmation operations behind the existing workspace session."""

from ..daybook import DayContext
from ..vision.storage import require_encrypted
from ..workspace_features import require_enabled
from . import coaching, food, history, insights, playback

ROOT = "/v1/workspace/activity-"


def request(api, method, name, query, device, problem):
    if device not in ("mac", "iphone"):
        raise problem(403, "Use an unlocked Nex device.")
    store = api.app.store
    require_enabled(store, "activities")
    if method == "GET":
        if name == "insights":
            context = DayContext.parse(query.get("day"), query.get("time_zone", "UTC"))
            return insights.dashboard(store, context, int(query.get("days", 1)))
        if name == "coaching":
            return coaching.settings(store)
        if name == "foods":
            return food.search(store, query.get("q", ""))
    elif method == "PUT" and name == "coaching":
        require_encrypted(store)
        return coaching.settings(store, api.object(5000))
    elif method == "POST":
        if name == "speech":
            return playback.authorize(api)
        if name == "habits":
            data = api.object(3000)
            if data.get("action") == "delete":
                history.delete_habit(store, data)
            else:
                require_encrypted(store)
                history.save_habit(store, data)
            return {"ok": True}
        if name == "edit":
            data = api.object(800_000)
            if data.get("action") != "delete":
                require_encrypted(store)
            history.edit(store, data)
            return {"ok": True}
    raise problem(404, "This activity operation is unavailable.")
