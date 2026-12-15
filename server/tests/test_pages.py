"""Two signed-in clients, an isolated guest and private Page operations over TLS."""

import json
from unittest.mock import Mock, patch
from uuid import uuid4

from nex.accounts.credentials import Credentials
from nex.pages.storage import Pages
from nex.workspace_schema import migrate_workspace
from test_account_writes import write_grant
from test_hosted_accounts import PASSWORD, HostedAccountFixture

ROOT = "workspace/pages"
BOOKS = {"title": "Books", "html": "<main></main>", "javascript": "document.querySelector('main').textContent='Books'"}


def change(operation, revision=0, draft=0, **values):
    return dict(operation=operation, request_id=str(uuid4()), revision=revision, draft_revision=draft, **values)


class PageRoutes(HostedAccountFixture):
    def setUp(self):
        super().setUp()
        self.store = self.host.owner.store
        self.phone = self.register_device("iphone")
        self.session = self.unlock(self.phone)
        self.path = "/" + str(uuid4())
        self.generate = Mock()
        self.host.engines.generate_page = self.generate

    def call(self, method, suffix="", body=None, status=200):
        return self.request(method, ROOT + suffix, self.phone["token"], workspace=self.session, body=body, status=status)

    def test_unlock_isolation_pagination_and_directory_sync(self):
        self.request("GET", ROOT, self.phone["token"], status=403)
        self.request("GET", ROOT, status=401)
        self.assertIn("daybook", [item["name"] for item in self.call("GET", "/catalog")["sources"]])
        pages = Pages(self.store)
        for index in range(87):
            pages.write(str(uuid4()), BOOKS | {"title": f"Étagère {index}"}, 0, 0, request_id=str(uuid4()), save=True)
        first = self.call("GET")
        self.assertEqual(len(first["items"]), 40)
        self.assertTrue(self.call("GET", f"?version={first['version']}")["unchanged"])
        ids = set()
        path = "?q=%C3%89TAG%C3%88RE"
        while True:
            part = self.call("GET", path)
            ids.update(item["id"] for item in part["items"])
            if "next_cursor" not in part:
                break
            path = "?cursor=" + part["next_cursor"]
        self.assertEqual(len(ids), 87)
        self.accounts.create("guest", PASSWORD)
        guest = self.login("guest")
        unlocked = self.unlock(guest)
        self.assertEqual(self.request("GET", ROOT, guest["token"], workspace=unlocked)["items"], [])
        self.request("GET", ROOT + "/" + ids.pop(), guest["token"], workspace=unlocked, status=404)

    def test_save_state_restore_duplicate_delete_and_cross_device_conflict(self):
        mac = self.register_device("mac")
        session = self.unlock(mac)

        def desktop(method, body=None, status=200):
            return self.request(method, ROOT + self.path, mac["token"], workspace=session, body=body, status=status)

        draft = change("draft", document=BOOKS)
        one = self.call("PUT", self.path, draft)
        self.assertEqual(one, self.call("PUT", self.path, draft))
        self.assertEqual(desktop("GET"), one)
        self.assertEqual(one["summary"]["revision"], 0)
        desktop("PUT", change("save", document=BOOKS), 409)
        saved = desktop("PUT", change("save", 0, 1, document=BOOKS))
        version = saved["summary"]["version"]
        self.assertTrue(self.call("GET", self.path + f"?version={version}")["unchanged"])
        state = {"revision": 1, "state_revision": 0, "state_json": '{"ratings":{"Ulysses":5}}'}
        self.assertEqual(self.call("PUT", self.path + "/state", state), {"state_revision": 1})
        self.call("PUT", self.path + "/state", state | {"state_json": "null"}, 409)
        self.call("PUT", self.path + "/state", state | {"state_json": "[NaN]"}, 400)
        desktop("PUT", change("save", 1, document=BOOKS | {"title": "Favourites"}))
        self.call("PUT", self.path, change("save", 1, document=BOOKS), 409)
        restored = self.call("POST", self.path, change("restore", 2))
        self.assertEqual(restored["document"]["title"], "Favourites")
        self.assertEqual(restored["draft"]["title"], "Books")
        self.assertEqual(restored["state_json"], state["state_json"])
        duplicate = change("duplicate", 2, 2)
        copy = self.call("POST", self.path, duplicate)
        self.assertEqual(copy, self.call("POST", self.path, duplicate))
        self.assertEqual(copy["state_json"], state["state_json"])
        self.assertNotEqual(copy["summary"]["id"], self.path[1:])
        self.call("POST", self.path, change("discard", 2, 2))
        remove = change("delete", 2)
        self.call("POST", self.path, remove)
        self.call("POST", self.path, remove)
        desktop("GET", status=404)
        self.call("PUT", self.path, draft, 404)

    def test_discard_removes_draft_only_entry_and_preserves_saved_page(self):
        draft = change("draft", document=BOOKS)
        self.call("PUT", self.path, draft)
        discard = change("discard", 0, 1)
        self.call("POST", self.path, discard)
        self.call("POST", self.path, discard)
        self.assertEqual(self.call("GET")["items"], [])
        self.call("GET", self.path, status=404)
        self.call("PUT", self.path, draft, 404)

        saved_path = "/" + str(uuid4())
        original = self.call("PUT", saved_path, change("save", document=BOOKS))
        self.call("PUT", saved_path, change("draft", 1, document=BOOKS | {"title": "Draft"}))
        version = self.call("GET")["version"]
        self.call("POST", saved_path, change("discard", 1), 409)
        self.call("POST", saved_path, change("discard", 1, 1))
        entries = self.call("GET", f"?version={version}")["items"]
        self.assertEqual([(item["id"], item["draft_revision"]) for item in entries], [(saved_path[1:], 0)])
        saved = self.call("GET", saved_path)
        self.assertIsNone(saved["draft"])
        self.assertEqual(saved["document"], original["document"])

    def test_editor_conversation_retry_and_model_outage(self):
        self.generate.side_effect = [json.dumps({"mode": "clarify", "message": "Choose a measurement."}),
                                     json.dumps({"mode": "draft", "files": ["css"], "message": "Edited.",
                                                 "brief": "Use a grid."}), json.dumps({"source": "main{display:grid}"}),
                                     None]
        self.call("PUT", self.path, change("save", document=BOOKS))
        request = change("ask", 1, document=BOOKS, question="Display the books differently.")
        self.call("PUT", self.path, request)
        self.call("PUT", self.path, request)
        self.assertEqual(self.generate.call_count, 1)
        result = self.call("PUT", self.path, change("ask", 1, 1, document=BOOKS, question="Make it a grid."))
        self.assertIn("Choose a measurement", str(self.generate.call_args_list[1]))
        self.assertEqual(result["draft"]["css"], "main{display:grid}")
        self.assertFalse(result["document"]["css"])
        self.call("PUT", self.path, change("ask", 1, 2, document=BOOKS, question="Another change"), 503)
        self.assertEqual(self.call("GET", self.path), result)

    def test_reject_invalid_inputs(self):
        for fields in ({"html": "a" * 131073}, {"bindings_json": '[{"id":"file","source":"file:///"}]'},
                       {"frequency_minutes": 1}, {"actions_json": '[{"id":"archive","tool":"archive_email"}]'},
                       {"bindings_json": '[{"id":"a","source":"gmail","url":"https://example.test"}]'}):
            self.call("PUT", self.path, change("save", document=BOOKS | fields), 400)
        self.assertFalse(self.call("GET")["items"])

    def test_failed_page_then_keep_reopen_and_retry_from_another_device(self):
        prompt = "A page for favorite book tracking."
        empty = {"title": "Untitled"}
        self.generate.return_value = '{"mode":"draft","message":"Invalid","files":["bad"]}'
        failed = self.call("PUT", self.path, change("ask", document=empty, question=prompt), 422)
        self.assertIn("Page", failed["error"])
        self.assertFalse(self.call("GET")["items"])
        keep = change("draft", document=empty, pending_prompt=prompt)
        draft = self.call("PUT", self.path, keep)
        self.assertEqual(self.call("PUT", self.path, keep), draft)
        self.call("PUT", self.path, keep | {"pending_prompt": "Edited"}, 409)
        self.call("PUT", self.path, change("draft", 0, 1, document=empty, pending_prompt="🌱" * 2001), 400)
        self.assertNotIn(prompt, str(self.call("GET")))
        mac = self.register_device("mac")
        session = self.unlock(mac)
        opened = self.request("GET", ROOT + self.path, mac["token"], workspace=session)
        self.assertEqual(opened["pending_prompt"], prompt)
        self.assertEqual(opened["conversation"], [])
        self.assertNotIn("pending_prompt", opened["draft"])
        self.generate.side_effect = [
            json.dumps({"mode": "draft", "title": "Books", "files": ["html", "css", "javascript"],
                        "message": "Try the list.", "brief": "Show the list."}),
            *(json.dumps({"source": value}) for value in ("<main>Books</main>", "main{}", "let books = []")),
        ]
        retry = change("ask", 0, 1, document=opened["draft"], question=opened["pending_prompt"])
        result = self.request("PUT", ROOT + self.path, mac["token"], workspace=session, body=retry)
        self.assertEqual(self.call("PUT", self.path, retry), result)
        self.assertEqual(result["pending_prompt"], "")
        self.assertIn("Books", result["draft"]["html"])
        self.assertEqual([item["text"] for item in result["conversation"]], [prompt, "Try the list."])

    def test_existing_drafts_migrate_and_clear_pending_text_on_save_or_discard(self):
        self.call("PUT", self.path, change("draft", document=BOOKS))
        with self.store.connect() as db:
            db.execute("ALTER TABLE pages DROP COLUMN pending_prompt")
            migrate_workspace(db, self.store.root)
        migrated = self.call("GET", self.path)
        self.assertEqual(migrated["pending_prompt"], "")
        self.assertEqual(migrated["draft"]["html"], BOOKS["html"])
        self.call("PUT", self.path, change("draft", 0, 1, document=BOOKS, pending_prompt="Edit later"))
        legacy = self.call("PUT", self.path, change("draft", 0, 2, document=BOOKS))
        self.assertEqual(legacy["pending_prompt"], "Edit later")
        saved = self.call("PUT", self.path, change("save", 0, 3, document=BOOKS))
        self.assertEqual(saved["pending_prompt"], "")
        self.call("PUT", self.path, change("draft", 1, document=BOOKS, pending_prompt="Another edit"))
        self.call("POST", self.path, change("discard", 1, 4))
        self.assertEqual(self.call("GET", self.path)["pending_prompt"], "")

    def prepare_email(self):
        write_grant(Credentials(self.store.root), "google", {"gmail": True})
        provider = self.enterContext(patch("nex.accounts.write_actions.request", return_value=({"id": "sent"}, {})))
        doc = BOOKS | {"actions_json": '[{"id":"contact","tool":"send_email"}]'}
        self.call("PUT", self.path, change("save", document=doc))
        args = {"to": "a@example.test", "subject": "Reading", "body": "Thanks"}
        return provider, {"revision": 1, "request_id": str(uuid4()), "action_id": "contact",
                          "input_json": json.dumps(args)}

    def test_bound_approval_device_and_retries(self):
        provider, proposal = self.prepare_email()
        self.generate.return_value = "WRITE"
        path = self.path + "/actions"
        self.call("POST", path, proposal | {"action_id": "other"}, 400)
        pending = self.call("POST", path, proposal)
        self.assertEqual(pending["status"], "pending")
        self.assertEqual(pending["tool_name"], "send_email")
        self.assertEqual(json.loads(pending["arguments_json"]), json.loads(proposal["input_json"]))
        self.assertEqual(self.call("POST", path, proposal), pending)
        self.call("POST", path, proposal | {"input_json": "{}"}, 409)
        self.assertEqual(self.generate.call_count, 1)
        approve = {"revision": 1, "decision": "approve_once"}
        decide = path + "/" + pending["id"]
        mac = self.register_device("mac")
        self.request("POST", ROOT + decide, mac["token"], body=approve, workspace=self.unlock(mac), status=404)
        self.call("POST", decide, approve | {"revision": 2}, 409)
        provider.assert_not_called()
        result = self.call("POST", decide, approve)
        self.assertEqual(result["status"], "executed")
        self.assertEqual(json.loads(result["receipt_json"])["status"], "ok")
        self.assertEqual(result, self.call("POST", decide, approve))
        self.assertEqual(result, self.call("POST", path, proposal))
        provider.assert_called_once()

    def test_sentinel_owner_and_changed_page_can_each_block_dispatch(self):
        provider, proposal = self.prepare_email()
        self.generate.side_effect = ["DENY", "APPROVE", "APPROVE"]
        path = self.path + "/actions"
        first, second, third = (self.call("POST", path, proposal | {"request_id": str(uuid4())}) for _ in range(3))
        approve = {"revision": 1, "decision": "approve_once"}
        self.assertEqual(self.call("POST", path + "/" + first["id"], approve)["status"], "denied")
        self.call("POST", path + "/" + second["id"], approve | {"decision": "deny"})
        self.assertEqual(self.call("POST", path + "/" + second["id"], approve)["status"], "denied")
        self.call("PUT", self.path, change("save", 1, document=BOOKS))
        self.call("POST", path + "/" + third["id"], approve, 409)
        provider.assert_not_called()

    def test_retry_during_inflight_write_does_not_dispatch_twice(self):
        provider, proposal = self.prepare_email()
        self.generate.return_value = "APPROVE"
        path = self.path + "/actions"
        pending = self.call("POST", path, proposal)
        decide = path + "/" + pending["id"]
        approve = {"revision": 1, "decision": "approve_once"}
        observed = []

        def during_call(*args, **kwargs):
            observed.append(self.call("POST", decide, approve)["status"])
            return {"id": "sent"}, {}

        provider.side_effect = during_call
        self.assertEqual(self.call("POST", decide, approve)["status"], "executed")
        self.assertEqual(observed, ["approved_once"])
        provider.assert_called_once()

    def test_revoking_write_access_invalidates_approval(self):
        provider, proposal = self.prepare_email()
        self.generate.return_value = "APPROVE"
        path = self.path + "/actions"
        pending = self.call("POST", path, proposal)
        write_grant(Credentials(self.store.root), "google", {})
        approve = {"revision": 1, "decision": "approve_once"}
        self.assertEqual(self.call("POST", path + "/" + pending["id"], approve)["status"], "failed")
        provider.assert_not_called()
