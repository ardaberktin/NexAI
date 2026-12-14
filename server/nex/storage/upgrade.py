"""Offline conversion. Reopen and verify every encrypted copy before moving any original."""

import os
import shutil
from contextlib import ExitStack

from ..audio_files import sync_directory
from ..vision.migration import independent, stopped, summary, verify
from .volume import Volume, private, require


def previous(source):
    return source.with_name(source.name + ".before-encryption")


def check_inputs(items):
    paths = [path for item in items for path in (item.root, item.home, previous(item.root))]
    independent([*paths, items[0].keys.parent])
    require((items[0].root / "access.json").is_file(), "Expected an existing Nex archive.")
    for item in items:
        private(item.root)
        require(not item.root.is_mount(), "Cannot migrate a mounted archive.")
        require(not any(os.path.lexists(path) for path in (item.home, item.keys, previous(item.root))),
                "Found existing encryption state or a previous copy. Preserve it before retrying.")
        require(shutil.disk_usage(item.root).free > summary(item.root)[1] + 2**31, "Insufficient free space.")


def copy_and_check(item, stop):
    source = item.root
    # All identifiers, paths and keys are for the final location. Only the temporary
    # plaintext view lives at a different path during the two validation passes.
    temporary = Volume(source, item.keys.parent)
    temporary.root = item.home.with_name(item.home.name + ".preparing")
    temporary.create()
    with temporary.mounted() as target:
        shutil.copytree(source, target, symlinks=True, dirs_exist_ok=True)
        verify(source, target)
    require(not stop.is_set(), "Migration interrupted. Original locations have not changed.")
    with temporary.mounted() as target:
        verify(source, target)
    temporary.mark_ready()
    temporary.root.rmdir()
    print("Encrypted copy reopened and verified.", flush=True)


def restore(source):
    if source.exists():
        source.rmdir()  # Only an empty, unmounted placeholder may be removed.
    previous(source).rename(source)
    sync_directory(source.parent)


def migrate(items, stop):
    check_inputs(items)
    with stopped(items[0].root), ExitStack() as rollback:
        for item in items:
            copy_and_check(item, stop)
        require(not stop.is_set(), "Migration interrupted. Original locations have not changed.")
        for item in items:
            source = item.root
            source.rename(previous(source))
            rollback.callback(restore, source)
            source.mkdir(mode=0o700)
            sync_directory(source.parent)
        rollback.pop_all()
    print("Migration verified. Retain the private .before-encryption originals until cutover is checked.")
