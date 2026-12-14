"""Private workspace routes. Device identity comes from the authenticated connection."""

from ..personal_files import PersonalConflict
from . import activity, images, memory

ROOT = "/v1/workspace/studio/"


def request(api, method, path, query, device, problem):
    if device not in ("mac", "iphone"):
        raise problem(403, "Open the unlocked Nex workspace.")
    store = api.app.store
    resource = path.removeprefix(ROOT)
    if resource == "activity":
        if method == "GET":
            return activity.observe(store, api.client_identity.id, query.get("cursor"))
        if method == "POST":
            return activity.control(store, api.client_identity.id, api.object(512))
    if resource == "memory" and method == "POST":
        data = api.object(24_000)
        try:
            return memory.preview(data, api.app.engines.generate_background, api.app.assistant.personal)
        except PersonalConflict as exc:
            raise problem(409, str(exc)) from exc
        except RuntimeError as exc:
            raise problem(503, str(exc)) from exc
    if resource == "picture":
        if method == "PUT":
            return images.picture(store, api.object(2_100_000))
        if method == "GET":
            return images.picture(store)
    if resource == "image" and method == "GET":
        try:
            return images.generated(store, query.get("id", ""))
        except LookupError as exc:
            raise problem(404, str(exc)) from exc
    raise problem(404, "Unknown workspace operation.")
