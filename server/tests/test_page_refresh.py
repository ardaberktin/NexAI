"""Synthetic scheduled and interactive Page datasets, without network or a real model."""

import json
import tempfile
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from nex import workspace_features
from nex.mcp.tool import Tool
from nex.pages.actions import ActionRequests
from nex.pages.refresh import PageRefresh
from nex.pages.sources import fetch
from nex.pages.storage import Pages
from nex.store import Store
from test_mcp_connections import READ, SECRET, WRITE, MCPFixture


def save(pages, page_id, bindings, revision=0, actions=None):
    doc = {"title": "My workspace", "html": "<main>Timeline</main>", "frequency_minutes": 15,
           "bindings_json": json.dumps(bindings), "actions_json": json.dumps(actions or [])}
    return pages.write(page_id, doc, revision, 0, request_id=str(uuid4()), save=True)


class RefreshTests(TestCase):
    def setUp(self):
        self.store = Store(self.enterContext(tempfile.TemporaryDirectory()), 0, 2**26)
        self.generate = Mock()
        self.pages = Pages(self.store)
        self.worker = PageRefresh(self.store, self.generate)
        self.page = str(uuid4())
        self.now = datetime.now(UTC)

    def data(self):
        return json.loads(self.pages.detail(self.page)["data_json"])

    def test_upgrade_existing_database_and_reopen_with_state(self):
        # Recreate a legacy workspace without the additive Page tables.
        with self.store.connect() as db:
            self.store.add_memory(db, "legacy", self.now.isoformat(), "recording", "mac", "Retained entry")
            for table in ("pages", "page_directory", "page_requests", "retired_pages", "page_actions"):
                db.execute(f"DROP TABLE {table}")
        migrated = Pages(Store(self.store.root, 0, 2**26))
        save(migrated, self.page, [])
        migrated.save_state(self.page, 1, 0, '{"books":["A"]}')
        reopened = Pages(Store(self.store.root, 0, 2**26))
        self.assertEqual(reopened.detail(self.page)["state_json"], '{"books":["A"]}')
        self.assertEqual(reopened.store.search("Retained")[0]["id"], "legacy")

    def test_whole_day_timeline_and_local_pagination(self):
        for hour in range(5):
            key = str(uuid4())
            stamp = self.now.replace(hour=hour).isoformat(timespec="milliseconds")
            self.store.save_recording(key, "iphone", stamp, 20, "ambient", False, "en", b"fixture", zone="UTC")
            with self.store.connect() as db:
                db.execute("UPDATE recordings SET state='ready',transcript='A conversation.' WHERE id=?", (key,))
                self.store.add_memory(db, key, stamp, "recording", "iphone", f"Full recording {hour}")
        save(self.pages, self.page, [{"id": "groups", "source": "daybook", "offset": 1, "limit": 2},
                                    {"id": "history", "source": "archive", "offset": 2, "limit": 3},
                                    {"id": "periods", "source": "activities"}, {"id": "facts", "source": "memory"},
                                    {"id": "plans", "source": "goals"}, {"id": "docs", "source": "files"}])
        self.assertTrue(self.worker.run(self.now))
        data = self.data()
        self.assertEqual(data["groups"]["total"], 5)
        self.assertEqual(len(data["groups"]["items"]), 2)
        self.assertTrue(data["groups"]["has_more"])
        self.assertFalse(data["groups"]["complete"])
        self.assertEqual(data["history"]["items"][0]["text"], "Full recording 2")
        self.assertIn("pending", data["periods"])
        for name in ("facts", "plans", "docs"):
            self.assertEqual(data[name]["status"], "ok")
        workspace_features.update(self.store, "daybook", False)
        self.assertEqual(self.data()["groups"]["status"], "unavailable")
        self.assertFalse(self.data()["groups"]["items"])
        self.assertEqual(self.data()["history"], data["history"])

    def test_refresh_coalesces_and_preserves_code_and_concurrent_state(self):
        self.now -= timedelta(seconds=1)  # Worker sampled the time just before the save.
        first = save(self.pages, self.page, [{"id": "today", "source": "daybook"}])
        self.pages.refresh(self.page, 1)
        self.pages.refresh(self.page, 1)

        def gathering(read):
            self.pages.save_state(self.page, 1, 0, '{"rating":5}')
            self.pages.refresh(self.page, 1)
            self.assertFalse(self.worker.run(self.now))
            return fetch(read)

        with patch("nex.pages.refresh.fetch", side_effect=gathering) as reader:
            self.assertTrue(self.worker.run(self.now))
            reader.assert_called_once()
        self.assertEqual(self.data()["today"]["status"], "ok")
        self.assertFalse(self.worker.run(self.now + timedelta(minutes=10)))
        due = self.now + timedelta(minutes=16)
        workspace_features.update(self.store, "goals", False)
        self.assertFalse(self.worker.run(due))
        workspace_features.update(self.store, "goals", True)
        self.assertTrue(self.worker.run(due))
        self.assertFalse(self.worker.run(due))
        current = self.pages.detail(self.page)
        self.assertEqual(current["state_json"], '{"rating":5}')
        self.assertEqual(first["document"], current["document"])
        self.assertGreater(current["data_revision"], first["data_revision"])
        self.assertFalse(current["refreshing"])

    def test_important_mail_and_cited_research_stale_on_failure(self):
        save(self.pages, self.page, [{"id": "priority", "source": "gmail", "priority": True},
                                    {"id": "papers", "source": "web", "query": "Urban gardens"}])
        mails = [{"subject": "Digest", "body": "Monthly events"}, {"subject": "Reply", "body": "Due tomorrow"}]
        article = SimpleNamespace(title="Roof gardens", url="https://example.test/gardens", text="Research material")
        self.generate.return_value = "2"
        with (patch("nex.pages.providers.prepare_account", return_value=("Gmail", mails, "")),
              patch("nex.pages.providers.lookup", return_value=[article])):
            self.assertTrue(self.worker.run(self.now))
        data = self.data()
        self.assertEqual(data["priority"]["items"], [mails[1]])
        self.assertEqual(data["papers"]["sources"], [article.url])
        self.assertFalse(data["papers"]["complete"])
        stamp = self.pages.detail(self.page)["refreshed"]
        self.pages.refresh(self.page, 1)
        with patch("nex.pages.refresh.fetch", side_effect=OSError("Private details")):
            self.worker.run(self.now + timedelta(minutes=1))
        current = self.pages.detail(self.page)
        self.assertEqual(self.data()["priority"]["status"], "stale")
        self.assertEqual(self.data()["papers"]["items"], data["papers"]["items"])
        self.assertEqual(current["refreshed"], stamp)
        self.assertNotIn("Private details", str(current))

    def test_lease_recovery_new_revision_and_disable_during_read(self):
        bindings = [{"id": "today", "source": "daybook"}]
        save(self.pages, self.page, bindings)
        self.assertTrue(self.worker._claim(self.now))
        self.assertFalse(self.worker.run(self.now + timedelta(minutes=1)))
        self.assertTrue(self.worker.run(self.now + timedelta(minutes=16)))
        self.pages.refresh(self.page, 1)
        with patch("nex.pages.refresh.fetch", side_effect=lambda _read: save(self.pages, self.page, [], 1)):
            self.assertFalse(self.worker.run())
        self.assertFalse(self.data())
        save(self.pages, self.page, bindings, 2)
        with patch("nex.pages.refresh.fetch", side_effect=lambda _read: workspace_features.update(
                self.store, "pages", False)):
            self.assertFalse(self.worker.run())
        self.assertFalse(self.worker.run())
        workspace_features.update(self.store, "pages", True)
        self.assertFalse(self.pages.detail(self.page)["refreshing"])
        self.assertFalse(self.data())


class PageConnections(MCPFixture):
    def test_only_granted_reads_and_reviewed_writes(self):
        item = self.add()
        self.permission(item, WRITE, access="write")
        read, write = (Tool.discovered(tool).alias(item["id"]) for tool in (READ, WRITE))
        pages, page_id = Pages(self.store), str(uuid4())
        save(pages, page_id, [{"id": "stock", "source": read, "arguments": {"warehouse": "West"}},
                              {"id": "bad", "source": write}], actions=[{"id": "order", "tool": write}])
        worker = PageRefresh(self.store, Mock())
        now = datetime.now(UTC)
        self.assertTrue(worker.run(now))
        self.client.call.assert_called_once()
        data = json.loads(pages.detail(page_id)["data_json"])
        self.assertEqual(data["stock"]["items"][0]["count"], 23)
        self.assertNotIn(SECRET, str(data))
        self.assertEqual(data["bad"]["status"], "unavailable")
        self.assertTrue(worker.run(now + timedelta(minutes=16)))
        self.client.call.assert_called_once()
        self.assertEqual(json.loads(pages.detail(page_id)["data_json"])["stock"]["status"], "stale")
        actions = ActionRequests(self.store, "mac", Mock(return_value="APPROVE"))
        proposal = actions.propose(page_id, {"revision": 1, "request_id": str(uuid4()), "action_id": "order",
                                             "input_json": '{"count": 1}'})
        self.assertEqual(proposal["status"], "pending")
        decision = actions.decide(page_id, 1, proposal["id"], "approve_once")
        self.assertEqual(decision["status"], "executed")
        self.assertNotIn(SECRET, str(decision))
        self.assertEqual(self.client.call.call_count, 2)
