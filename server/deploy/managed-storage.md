# Managed encryption

For a fresh setup, run `bash deploy/install.sh` once from the server source directory. Create the first account from a Mac, iPhone or [trusted browser address](README.md#fresh-ubuntu-2404-host). Ordinary restarts require no user input. Account passwords, device sign-in, biometric approvals and private conversation policies retain separate roles.

## What protects the archive

The storage unit initializes a private [gocryptfs](https://github.com/rfjakob/gocryptfs) filesystem before the API can create its first account. It supplies a random 256-bit secret from a file readable only by the service user. A password change never requires re-encrypting the archive. No unlock material is sent to clients. The key and encrypted directory both need reliable persistent storage.

| Default location | Purpose |
| --- | --- |
| `~/.local/share/nex-data` | Decrypted view for the running service. Files copied out of this view are readable. |
| `~/.local/share/nex-data.encrypted/cipher` | Encrypted file contents and names, including the gocryptfs configuration. |
| `~/.config/nex/storage` | Private service key and matching volume metadata. Keep this directory separate from the encrypted archive. |

This protects an archive copied without its key. Anyone controlling the host, reading its service account or obtaining both backup components can read the data. File sizes and access patterns can be visible. Protect the host and backup media. Use additional host disk protection for physical theft. The user services disable core dumps through resource limits and request zero swap usage on supporting cgroup v2 hosts. The installer does not reconfigure system swap or hibernation. For manual disk unlocking see [LUKS2](encrypted-storage.md).

## Operations and recovery

- Check `systemctl --user status nex-storage nex` and `bash deploy/install.sh --check`. Both app services depend on the storage unit. An unavailable mount, conflicting existing directory or lost key should be investigated before restarting. Never initialize over a missing mount or replace a lost key.
- For a consistent backup, pause uploads, stop the app services and then stop `nex-storage.service`. Confirm the mount is gone. Copy the complete `.encrypted` directory, including hidden files, to independent backup media. Store a separate protected backup of the key directory. Do this for any additional audio store too. Keep the key directory out of source control, logs and chat.
- Test restoration in an isolated account or machine at the same absolute paths. Restore both components with original ownership and private permissions. The mount directory should be empty, mode 0700 and owned by the service user. Keep the same absolute storage paths because key slots and audio links depend on them. A different Tailscale IP also requires a new server link. Validate representative data and service startup before relying on the backup.
- Never mount the same encrypted directory from two writers. Do not force unmount a busy archive. Check for processes still using it. Restoring a rollback after new writes requires reconciling those writes first.

## Convert an existing unencrypted server

An administrator makes this change once. Keep the currently working release and a tested separate backup. Use a local Linux filesystem with FUSE 3, gocryptfs 2 and enough space for a full copy plus reserve. Stop both services and prevent automatic starts during conversion. Use the existing service account and the new source tree. Leave out `--audio` unless a separate audio directory is already configured.

```sh
python3.12 -B -m nex.storage --data "$NEX_DATA" --audio "$NEX_AUDIO" --migrate
```

Nex takes the archive lock, copies each directory with links intact, checks file hashes, modes and SQLite integrity, unmounts, reopens and verifies again before moving the originals. The previous directories remain alongside their original paths with the suffix `.before-encryption`. These are **plaintext**. Protect them and arrange retirement after an encrypted restore drill. If interrupted, preserve all paths and inspect their state before resuming. The tool refuses to overwrite partial data.

Use the [storage unit](nex-storage.service) with your Python, source and data paths. Include the same `--audio` path in its command when applicable. Apply [the dependency drop-in](managed-storage.conf) to both app services. For a separate audio directory, set `NEX_ENCRYPTED_AUDIO` to its absolute path on both. Keep the storage unit independent of the application version during a rollback. Enable the storage and app units, verify the mounts, check reconnects and test a controlled service restart. For failures before any writes, stop all units, unmount, and restore the originals only to empty unmounted paths before returning to the previous service configuration.
