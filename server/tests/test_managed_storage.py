"""Exercise setup and restart without using the machine's real archive or credentials."""

import io
import os
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from nex.storage.__main__ import bootstrap, locked, volumes
from nex.storage.mounts import named_mount, slot
from nex.storage.upgrade import migrate, previous
from nex.storage.volume import Volume, private
from nex.vision.storage import managed, protection, verify_startup


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.data = self.base / "my archive"
        self.keys = self.base / "keys"
        self.volume = Volume(self.data, self.keys)

    def test_rejects_existing_data_symlinks_and_missing_configs(self):
        self.data.mkdir()
        secret = self.data / "private"
        secret.write_bytes(b"fixture")
        with self.assertRaises(ValueError):
            self.volume.create()
        self.assertEqual(secret.read_bytes(), b"fixture")
        link = self.base / "copy"
        link.symlink_to(self.data)
        with self.assertRaises(ValueError):
            private(link)
        for other in (self.data, self.data / "users", self.volume.home / "keys"):
            with self.assertRaises(ValueError):
                volumes(self.data, None, other)
        with locked([self.volume]), self.assertRaises(BlockingIOError), locked([self.volume]):
            self.fail("Nested storage start")

    def test_no_plaintext_fallback_or_replacement_archive(self):
        self.data.mkdir(mode=0o700)
        with patch.dict(os.environ, {"NEX_MANAGED_STORAGE": "1"}):
            with self.assertRaisesRegex(ValueError, "Encrypted"):
                verify_startup(self.data)
            with patch("nex.vision.storage.managed", side_effect=[True, False]), self.assertRaises(ValueError):
                verify_startup(self.data, self.base / "other")
        self.volume.keys.mkdir(mode=0o700, parents=True)
        self.volume.ready.touch(mode=0o600)
        with patch.object(self.volume, "fingerprint", return_value=b""), self.assertRaises(ValueError):
            bootstrap(self.volume)
        self.assertFalse((self.data / "access.json").exists())

    def test_mount_requires_correct_owner_type_label_and_device(self):
        label = slot(self.data)
        entry = (r"27 26 0:33 / " + str(self.data).replace(" ", r"\040") +
                 f" rw - fuse.gocryptfs nex-{label} rw,user_id={os.getuid()},group_id=1000")
        for record, result in [(entry, True), (entry + ",allow_other", False),
                               (entry.replace("0:33", "0:32"), False),
                               (entry.replace(label, "different"), False),
                               (entry.replace("fuse.gocryptfs", "ext4"), False)]:
            with patch.object(Path, "open", return_value=io.StringIO(record)):
                self.assertEqual(named_mount(self.data, os.makedev(0, 33)), result)

    def test_failed_copy_never_moves_either_original(self):
        audio = self.base / "audio"
        for path in (audio, self.data):
            path.mkdir(mode=0o700)
        (self.data / "access.json").touch()
        (self.data / ".workspace.lock").touch()
        items = volumes(self.data, audio, self.keys)
        with patch("nex.storage.upgrade.copy_and_check", side_effect=[None, OSError]), self.assertRaises(OSError):
            migrate(items, threading.Event())
        for item in items:
            self.assertTrue(item.root.is_dir())
            self.assertFalse(previous(item.root).exists())

    @unittest.skipUnless(os.getenv("NEX_TEST_FUSE") == "1", "Needs a Linux FUSE user mount")
    def test_mount_encrypted_at_rest_reopen_and_migrate(self):
        with locked([self.volume]):
            self.volume.create()
            with self.volume.mounted():
                self.assertEqual(protection(self.data), "managed")
                (self.data / "users").mkdir()
                self.assertTrue(managed(self.data / "users"))
                with sqlite3.connect(self.data / "private.sqlite") as db:
                    db.execute("PRAGMA journal_mode=WAL")
                    db.execute("create table content (t)")
                    db.execute("insert into content values('fixture-private-value')")
                db.close()
            self.assertFalse(any(self.data.iterdir()))
            for file in self.volume.cipher.rglob("*"):
                self.assertNotIn("private.sqlite", file.name)
                if file.is_file():
                    self.assertNotIn(b"fixture-private-value", file.read_bytes())
            with Volume(self.data, self.keys).mounted():
                db = sqlite3.connect(self.data / "private.sqlite")
                self.assertEqual(db.execute("select t from content").fetchone(), ("fixture-private-value",))
                db.close()
            self.volume.key.rename(self.keys / "offline")
            with self.assertRaises(FileNotFoundError):
                self.volume.validate()
            self.assertFalse(self.volume.key.exists())
        self.check_existing()

    def check_existing(self):
        old = self.base / "older"
        audio = self.base / "audio"
        for root in (old, audio):
            root.mkdir(mode=0o700)
        (old / ".workspace.lock").touch()
        (old / "access.json").write_text("{}")
        (audio / "sample").write_bytes(b"fixture")
        (old / "link").symlink_to(audio / "sample")
        items = volumes(old, audio, self.keys)
        with locked(items):
            migrate(items, threading.Event())
            with items[0].mounted(), items[1].mounted():
                self.assertEqual((old / "link").read_bytes(), b"fixture")
                self.assertTrue(previous(old).is_dir())
                self.assertTrue(previous(audio).is_dir())
