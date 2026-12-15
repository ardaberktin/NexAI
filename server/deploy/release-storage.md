# Storage for versioned Linux releases

These optional operator tools support a user installation with a `current` symlink under `~/.local/share/nex`, separate `.release.<commit-prefix>.<eight-character-id>` directories and deployment receipts. Keep the tools outside the releases they manage. Install the entire deployment tools directory as a private copy and link its `nex-release`, `nex-stage.sh` and `release_storage/space.py` into the deployment user's path as `nex-release`, `nex-stage` and `excalibur-preflight`.

## Before deployment

Run `excalibur-preflight` on the host before transferring artifacts, pulling images or staging any project. The standalone check measures bytes available to the deployment user on `/`. It reports free GiB on stderr and warns below 20 GiB. Measurement errors fail the check. A low reading alone does not block a deployment. Keep stricter per-project space requirements in place. External pipelines need to call this command explicitly.

## Staging Nex

Use a private directory under `~/.local/share/nex/deployments` containing the trusted `nex-server-source.tar.gz` and an operator-supplied `verify-suite.sh`. Pass the full source commit, expected current commit and SHA-256 from the release build.

```bash
nex-stage "$receipt" "$commit" "$prior_commit" "$archive_sha256"
```

Staging verifies the archive and source files, prepares the environment, checks dependencies, runs lint and byte compilation, and calls the verification script with the receipt directory, commit and `staged`. The script must run the release tests and write the full commit to `verified-commit` only on success. Staging never switches the running services. For an alternative staging flow, call `nex-release prepare "$target"` after writing the new release's `source-commit`, before tests and outside the activation lock.

The pool in `~/.local/share/nex/environments` is keyed by the root and deploy requirements files, Python build, interpreter path, platform and CPU Torch selection. `nex-release seed` bootstraps an independent read-only copy from the verified live environment. Matching releases use a symlink. Changed requirements build a separate environment with the host's `~/.local/share/nex-live/uv`. Never install packages into a published environment. Include dependency changes in the tracked requirements files.

## Activation and retention

Keep the existing rollback and health checks. Take the exclusive `.nex-deploy.lock` while switching `current`, verifying both services and recording success. Preserve the receipt's `server.sha256`, `verified-commit`, absolute `previous-release` and `active-release` paths, and UTC `activated-utc` timestamp. Leave the lock before running retention.

Run `nex-release prune` to preview eligible directories. The command checks the source manifests, interpreter paths and both running service directories. It keeps the live commit, two previous distinct successful commits, and releases referenced by processes, mounts, user units or other environments. Additional runtime directories outside the standard search paths go in `~/.local/share/nex/.environment-roots`, one absolute directory per line. Missing configured paths stop cleanup.

`nex-release prune --apply` permanently removes eligible release directories. Receipts and shared environments remain outside these directories. Unactivated staging directories are excluded unless the operator explicitly identifies an abandoned older staging directory by basename with `--abandoned`.

Install the two `nex-release-retention.*` units in `~/.config/systemd/user/`, reload the user manager and enable the timer after reviewing the preview. The timer checks for a changed release every five minutes and rechecks outstanding references daily. Review results with `journalctl --user-unit=nex-release-retention.service`.
