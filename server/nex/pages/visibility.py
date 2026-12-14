"""Withdraw feature-dependent cached data in the same transaction as a feature switch."""

import json

DEPENDENCIES = {
    "activities": {"activities", "daybook"},
    "daybook": {"daybook"},
    "goals": {"goals", "files", "agenda"},
    "feed": {"feed", "files"},
}


def disable(db, feature):
    if feature == "pages":
        db.execute("UPDATE page_actions SET status='denied' WHERE status='pending'")
        db.execute("UPDATE pages SET refresh_id=NULL,requested=NULL,lease_until=NULL,version=version+1 "
                   "WHERE refresh_id IS NOT NULL")
        return
    if feature == "goals":
        db.execute("UPDATE pages SET refresh_id=NULL,lease_until=NULL,version=version+1 "
                   "WHERE requested IS NULL AND refresh_id IS NOT NULL")
    if feature not in DEPENDENCIES:
        return
    for row in db.execute("SELECT id,json_extract(document,'$.bindings_json') AS bindings,snapshot "
                          "FROM pages WHERE document IS NOT NULL"):
        keys = [b["id"] for b in json.loads(row["bindings"]) if b["source"] in DEPENDENCIES[feature]]
        if keys:
            data = json.loads(row["snapshot"])
            for key in keys:
                data[key] = {"items": [], "sources": [], "offset": 0, "total": None, "updated": None,
                             "complete": False, "has_more": False, "status": "unavailable"}
            db.execute("UPDATE pages SET snapshot=?,version=version+1,data_revision=data_revision+1,"
                       "refresh_id=NULL,requested=NULL,lease_until=NULL WHERE id=?",
                       (json.dumps(data, ensure_ascii=False, separators=(",", ":")), row["id"]))
