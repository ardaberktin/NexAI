"""Exercise fresh install and retries using a temporary home and fake host commands."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from deploy import install_host as installer


class ManagedInstallerTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        home = Path(directory)
        host = home / ".local/share/nex-server"
        server = host / "server"
        settings = {
            "HOME": home, "HOST": host, "SERVER": server, "PYTHON": host / "venv/bin/python",
            "DATA": host.parent / "nex-data", "UNITS": home / ".config/systemd/user",
            "MARKER": host / ".managed-v1", "SETUP": host / "setup.env",
        }
        self.enterContext(patch.multiple(installer, **settings))
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.enterContext(patch.object(installer, "check_host"))
        self.enterContext(patch.object(installer, "prerequisites"))
        self.enterContext(patch.object(installer, "links"))
        self.run_command = self.enterContext(patch.object(subprocess, "run"))
        self.run_command.return_value.stdout = "not-found"
        self.addCleanup(os.umask, os.umask(0o077))

    def invoke(self, *args):
        with patch.object(sys, "argv", ["install.sh", *args]):
            installer.main()

    def test_check_has_no_install_side_effects(self):
        self.invoke("--check")
        self.assertFalse(installer.HOST.exists())
        self.assertFalse(installer.UNITS.exists())
        self.assertTrue(all(call.args[0][:3] == ["systemctl", "--user", "show"]
                            for call in self.run_command.call_args_list))
        installer.prerequisites.assert_called_once_with(True)

    def test_refuses_unmanaged_storage_and_existing_units(self):
        for path in (installer.HOME / ".config/nex/storage", installer.UNITS / "nex-live.service",
                     installer.DATA.with_name("nex-data.encrypted"), installer.DATA / "access.json"):
            with self.subTest(path=path):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("original")
                with self.assertRaises(ValueError):
                    self.invoke()
                self.assertEqual(path.read_text(), "original")
                path.unlink()
        with self.assertRaises(ValueError):
            self.invoke()
        installer.prerequisites.assert_not_called()

    def test_managed_units_and_retry_do_not_overwrite_changes(self):
        os.environ.update(NEX_SETUP_USER_ID="23", NEX_SETUP_HOSTNAME="nex.test",
                          NEX_SETUP_CERT="/certs/nex.crt", NEX_SETUP_KEY="/certs/nex.key")
        self.invoke()
        self.assertTrue(installer.MARKER.is_file())
        self.assertTrue((installer.SERVER / "nex/__main__.py").is_file())
        self.assertIn("NEX_SETUP_HOSTNAME='nex.test'", installer.SETUP.read_text())
        for unit in ("nex.service", "nex-live.service"):
            policy = installer.UNITS / f"{unit}.d/10-managed-storage.conf"
            body = policy.read_text()
            self.assertIn("BindsTo=nex-storage.service", body)
            self.assertIn("After=nex-storage.service", body)
            self.assertIn("NEX_MANAGED_STORAGE=1", body)
        self.assertFalse((installer.UNITS / "nex-live.service").exists())
        self.assertIn("Type=notify", (installer.UNITS / "nex-storage.service").read_text())
        self.invoke()
        installer.prerequisites.assert_called_once_with(False)
        local = installer.UNITS / "nex.service"
        local.write_text("local changes")
        with self.assertRaises(ValueError):
            self.invoke()
        self.assertEqual(local.read_text(), "local changes")

    def test_unsafe_or_incomplete_environment_refused(self):
        for settings in ({"NEX_SETUP_CERT": "/alone"}, {"NEX_SETUP_KEY": "relative"},
                         {"NEX_SETUP_USER_ID": "4\nOTHER=15"}):
            with patch.dict(os.environ, settings), self.assertRaises(ValueError):
                installer.setup_environment()

    def test_dependency_failure_does_not_touch_data_or_services(self):
        self.run_command.side_effect = subprocess.CalledProcessError(1, ["venv"])
        with self.assertRaises(subprocess.CalledProcessError):
            installer.prepare("")
        self.assertFalse(installer.HOST.exists())
        self.assertFalse(installer.UNITS.exists())
        self.assertFalse(installer.DATA.exists())
