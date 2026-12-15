import contextlib
import hashlib
import io
import shutil
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from deploy.release_storage.references import environment_references
from deploy.release_storage.retention import (
    Activation,
    candidates,
    history,
    prune,
    release_commit,
)
from deploy.release_storage.space import WARNING_BYTES, check_space


class TestReleaseStorage(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.releases = []
        self.records = {}
        for index in range(6):
            commit = str(index) * 40
            directory = self.root / f".release.{commit[:7]}.abcdefgh"
            (directory / "nex").mkdir(parents=True)
            (directory / ".venv/bin").mkdir(parents=True)
            (directory / ".venv/bin/python").touch()
            (directory / "source-commit").write_text(commit)
            digest = hashlib.sha256(commit.encode()).hexdigest()
            (directory / "server.sha256").write_text(f"{digest}  ./source-commit\n")
            previous = self.releases[-1] if self.releases else self.root
            date = datetime.now(UTC) + timedelta(hours=index)
            self.records[directory] = Activation(directory, previous, date, directory)
            self.releases.append(directory)
        self.current = self.releases[-1]
        (self.root / "current").symlink_to(self.current)

    def test_only_superseded_releases_are_eligible(self):
        self.records.pop(self.releases[1])
        retained = history(self.root, self.records)
        self.assertEqual(retained, self.releases[-3:][::-1])
        self.assertEqual(
            candidates(self.root, self.records, retained, {self.releases[0]}),
            [self.releases[2]],
        )

    def test_broken_chain_and_corrupt_rollback_stop_cleanup(self):
        old = self.records.pop(self.releases[-2])
        with self.assertRaises(ValueError):
            history(self.root, self.records)
        self.records[old.path] = old
        (old.path / "source-commit").write_text("bad")
        with self.assertRaises(ValueError):
            history(self.root, self.records)

    def test_duplicate_commit_does_not_consume_a_rollback_slot(self):
        original = self.current
        duplicate = self.root / ".release.5555555.duplicat"
        shutil.copytree(original, duplicate)
        receipt = self.root / "original-receipt"
        receipt.mkdir()
        (receipt / "verified-commit").write_text("5" * 40)
        item = self.records[original]
        self.records[original] = Activation(original, item.previous, item.date, receipt)
        self.records[duplicate] = Activation(
            duplicate, original, item.date + timedelta(seconds=1), duplicate
        )
        link = self.root / "current"
        link.unlink()
        link.symlink_to(duplicate)
        wanted = [duplicate, self.releases[-2], self.releases[-3]]
        self.assertEqual(history(self.root, self.records), wanted)
        shutil.rmtree(original)
        self.assertEqual(history(self.root, self.records), wanted)

    def test_reject_symlinks_traversal_and_arbitrary_paths(self):
        link = self.root / ".release.1234567.abcdefgh"
        link.symlink_to(self.current)
        for invalid in (
            link,
            self.root / "audio",
            self.root / "a/../" / self.current.name,
        ):
            with self.assertRaises(ValueError):
                release_commit(self.root, invalid)

    def test_cross_environment_links_and_launchers(self):
        first, second, third = self.releases[:3]
        (self.current / ".venv/bin/run").write_text(f"#!{first}/.venv/bin/python\n")
        (self.root / "other").symlink_to(second / ".venv")
        (self.root / "extra.pth").write_text(f"{third}/nex\n")
        (first / "pyvenv.cfg").write_text(f"home = {first}/.venv")
        references = set(environment_references(self.root, [self.root]))
        self.assertEqual(references, {first, second, third, self.current})

    def test_symlink_through_another_interpreter_preserves_release(self):
        first = self.releases[0]
        python = first / ".venv/bin/python"
        python.unlink()
        python.symlink_to("/usr/bin/python3")
        (self.root / "interpreter").symlink_to(python)
        self.assertIn(first, environment_references(self.root, [self.root]))

    @patch("deploy.release_storage.retention.process_references", return_value=[])
    @patch("deploy.release_storage.retention.check_running")
    @patch("deploy.release_storage.retention.protected_releases")
    def test_preview_then_cleanup_protects_live_releases_and_staging(
        self, refs, running, processes
    ):
        refs.return_value = {self.releases[1]}
        for record in self.records.values():
            receipt = self.root / "deployments" / record.path.name
            receipt.mkdir(parents=True)
            (receipt / "activated-utc").write_text(record.date.isoformat())
            (receipt / "active-release").write_text(str(record.path))
            (receipt / "previous-release").write_text(str(record.previous))
            (receipt / "verified-commit").write_text(
                (record.path / "source-commit").read_text()
            )
            (receipt / "server.sha256").write_text(
                (record.path / "server.sha256").read_text()
            )
        stage = self.root / ".release.abc1234.abcdefgh"
        stage.mkdir()
        with contextlib.redirect_stdout(io.StringIO()):
            prune(self.root)
            self.assertTrue(all(path.is_dir() for path in self.releases))
            prune(self.root, apply=True)
        self.assertEqual(
            [p.exists() for p in self.releases], [False, True, False, True, True, True]
        )
        self.assertTrue(stage.is_dir())
        running.assert_called_with(self.current)
        self.assertTrue(processes.called)

    @patch("deploy.release_storage.space.shutil.disk_usage")
    def test_threshold_is_strict(self, usage):
        for delta in (-1, 0, 1):
            usage.return_value.free = WARNING_BYTES + delta
            with contextlib.redirect_stderr(io.StringIO()) as stream:
                self.assertEqual(check_space(), WARNING_BYTES + delta)
            self.assertEqual("WARNING" in stream.getvalue(), delta < 0)


class TestEnvironments(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.paths = []
        for digit in ("1", "2", "3"):
            path = self.root / f".release.{digit * 7}.abcdefgh"
            (path / "deploy").mkdir(parents=True)
            (path / "nex").mkdir()
            (path / "source-commit").write_text(digit * 40)
            (path / "deploy/live-requirements.txt").write_text("runtime==1")
            self.paths.append(path)
        (self.root / "current").symlink_to(self.paths[0])

    def test_fingerprint_includes_new_and_changed_specs(self):
        from deploy.release_storage.environments import fingerprint

        _first, second, third = self.paths
        (second / "requirements-studio.txt").write_text("extra==1")
        (third / "deploy/live-requirements.txt").write_text("runtime==2")
        self.assertEqual(len({fingerprint(path) for path in self.paths}), 3)

    def test_reuse_does_not_mutate_current_or_copy_launchers_verbatim(self):
        from deploy.release_storage.environments import prepare

        first, second, third = self.paths
        programs = first / ".venv/bin"
        programs.mkdir(parents=True)
        (programs / "python").touch()
        launcher = programs / "tool"
        launcher.write_text(f"#!{first}/.venv/bin/python\n")
        with patch("deploy.release_storage.environments.subprocess.run") as run:
            shared = prepare(self.root, second)
            count = run.call_count
            self.assertEqual(prepare(self.root, third), shared)
            self.assertEqual(run.call_count, count)
            with self.assertRaises(ValueError):
                prepare(self.root, third)
        self.addCleanup((shared / "bin").chmod, 0o700)
        self.addCleanup(shared.chmod, 0o700)
        self.assertEqual((second / ".venv").resolve(), (third / ".venv").resolve())
        self.assertEqual((shared / "bin/tool").read_text(), f"#!{shared}/bin/python\n")
        self.assertEqual((shared / "bin/tool").stat().st_mode & 0o222, 0)
        self.assertEqual(launcher.read_text(), f"#!{first}/.venv/bin/python\n")
        self.assertTrue(launcher.stat().st_mode & 0o200)
