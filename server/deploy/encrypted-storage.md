# Optional operator-managed LUKS2 storage

New hosts use [managed storage](managed-storage.md). This guide is for administrators choosing manual local unlocking.

Nex checks the filesystem device number against the active Linux device mapper UUID.
The supported layout is an ext4 filesystem directly on each unlocked LUKS2 mapping.
A bind mount from that filesystem also works. A volume stacked above LUKS through LVM,
a container hiding sysfs, or an unrelated encrypted volume will fail this check.
The operator must also verify that no mounts nested inside the archive redirect data
to plaintext storage. Keep swap encrypted or disabled. Exclude the service from core dumps.

Encryption protects a locked disk. Access while running still depends on host and
account permissions. Keep the archive owned by the service account with mode 0700
and a 0077 service umask. Use FileVault on Macs, a device passcode on iPhone and
OS-protected backups. Never send passphrases, key files or recovery material to Nex.

## Plan without changing data

Run from the prepared server checkout as the Nex service user. Set ARCHIVE and AUDIO
to the two existing directories. Omit both audio arguments for a single-volume installation.
The plan walks the current directories and prints file counts and sizes without filenames.
It returns a nonzero exit if any selected path lacks verified LUKS2 protection.

```sh
.venv/bin/python -B -m nex.vision.migration plan --archive "$ARCHIVE" --audio "$AUDIO"
```

1. Prepare new, independent LUKS2 volumes or file-backed containers in free space
   using the host's disk tools. Use local passphrase prompts, keep an offline
   recovery copy and test a second unlock before relying on either volume.
   Never format the existing filesystem to perform this migration. Allow space for
   future video, audio quotas, restore testing, model assets and database growth.
2. Mount both new volumes at separate temporary mountpoints. Have the operator
   confirm their backing devices with `cryptsetup status` and `findmnt`. Set NEW
   and NEW_AUDIO to **absent** subdirectories of the two writable mountpoints.
   Do not use symlinks. Disable service autostart during migration. Stop both
   services and preserve the original paths. The copy, verification and backup
   operations take the archive's exclusive workspace lock.
3. Initialize a separate **local** restic repository with `restic -r "$REPO" init`.
   Use a new restore directory on a verified LUKS2 filesystem. The backup command
   prompts at the local terminal, checks all repository data, restores the just-created
   snapshot and compares file hashes, modes and symlinks. Keep the recovery password
   offline. Restored copies include the video key and require the same protection.

```sh
systemctl --user stop nex-live.service nex.service
.venv/bin/python -B -m nex.vision.migration backup --archive "$ARCHIVE" --audio "$AUDIO" \
    --repository "$REPO" --target "$NEW_RESTORE"
.venv/bin/python -B -m nex.vision.migration copy --archive "$ARCHIVE" --audio "$AUDIO" \
    --target "$NEW" --audio-target "$NEW_AUDIO"
.venv/bin/python -B -m nex.vision.migration verify --archive "$ARCHIVE" --audio "$AUDIO" \
    --target "$NEW" --audio-target "$NEW_AUDIO"
```

4. Preserve the stopped originals for rollback. Mount the verified archive and
   audio directories at their **original absolute paths** with bind mounts to keep
   absolute audio links valid. Leave empty mountpoints inaccessible when unmounted.
   Avoid automatic unlocking. Arrange for an operator to open and mount both volumes
   locally after every reboot. Configure both user service drop-ins before restarting.

```ini
[Service]
Environment=NEX_REQUIRE_LUKS2=1
Environment=NEX_ENCRYPTED_AUDIO=/absolute/original/audio/path
LimitCORE=0
```

5. Omit NEX_ENCRYPTED_AUDIO when there is no separate audio store. Reload the user
   systemd manager, rerun the plan against the original paths, verify unmounted paths
   prevent startup, then restart the services on the unlocked volumes. Verify both
   listeners and model health, sign-in, the audio queue and private playback.
   Only after a successful restore drill and explicit owner approval should plaintext
   rollback copies be retired. Retained originals, disk snapshots and old backups
   are still sensitive. Deleting a file alone cannot ensure erasure on SSDs.
6. On verification failure leave the original directories untouched and the services
   stopped. Before any new writes, the operator can unmount the new bind mounts and
   restore the previous service configuration and paths. After any new writes, first
   take and verify a fresh snapshot and reconcile the intervening changes. Keep
   encrypted storage during a software rollback. Never point a live recorder at an
   empty mountpoint. Backups have their own retention and will contain deleted
   records until old snapshots expire and the repository is pruned.

See [Ubuntu disk encryption](https://documentation.ubuntu.com/security/security-features/storage/encryption-full-disk/)
and [restic repository verification](https://restic.readthedocs.io/en/stable/045_working_with_repos.html).
