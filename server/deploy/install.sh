#!/usr/bin/env bash
# Run from a checked-out or unpacked Nex Server tree as the intended service user.
set -euo pipefail
if ! command -v python3.12 >/dev/null; then
    echo 'Nex needs Python 3.12. On Ubuntu 24.04 install python3.12 first.' >&2
    exit 1
fi
exec python3.12 -I -B "$(dirname "$0")/install_host.py" "$@"
