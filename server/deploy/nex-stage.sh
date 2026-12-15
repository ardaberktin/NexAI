#!/usr/bin/env bash
# Stage a checksummed Nex server archive without switching either running service.
set -euo pipefail
umask 077
tools=$(dirname "$(readlink -f "$0")")
python3 -B "$tools/release_storage/space.py"

receipt=$(realpath -e -- "${1:?deployment receipt directory}")
commit=${2:?source commit}
prior=${3:?expected current commit}
digest=${4:?source archive SHA-256}
base="$HOME/.local/share/nex"
[[ $(dirname "$receipt") == "$base/deployments" ]]
[[ "$commit" =~ ^[a-f0-9]{40}$ && "$prior" =~ ^[a-f0-9]{40}$ && "$digest" =~ ^[a-f0-9]{64}$ ]]
cd "$receipt"
[[ ! -e staged-release && ! -e Nex-Server && ! -e verified-commit ]]
[[ $(cat "$base/current/source-commit") == "$prior" ]]
printf '%s  %s\n' "$digest" nex-server-source.tar.gz | sha256sum -c -
tar --no-same-owner -xzf nex-server-source.tar.gz
source_dir="$receipt/Nex-Server/server"
target=$(mktemp -d "$base/.release.${commit:0:7}.XXXXXXXX")
printf '%s\n' "$target" > staged-release
cp -a "$source_dir/." "$target/"
(cd "$source_dir" && find . -type f -print0 | sort -z | xargs -0 sha256sum) > server.sha256
cd "$target"
sha256sum -c --quiet "$receipt/server.sha256"
printf '%s\n' "$commit" > source-commit
"$tools/nex-release" prepare "$target"

export PYTHONDONTWRITEBYTECODE=1
"$HOME/.local/share/nex-live/uv" pip check --python "$target/.venv/bin/python"
.venv/bin/ruff check --config ruff.toml .
.venv/bin/python -m compileall -q nex
for script in deploy/stage-*.sh; do bash -n "$script"; done
bash "$receipt/verify-suite.sh" "$receipt" "$commit" staged
[[ $(cat "$receipt/verified-commit") == "$commit" ]]
[[ $(cat "$base/current/source-commit") == "$prior" ]]
