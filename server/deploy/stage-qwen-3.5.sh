#!/usr/bin/env bash
set -euo pipefail
umask 077

assets="${NEX_DATA:?Set NEX_DATA to the initialized Nex archive directory}/assets/live"
revision=e87f176479d0855a907a41277aca2f8ee7a09523
name=Qwen3.5-4B-Q4_K_M.gguf
digest=00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4
case "${1:-}" in ""|--text-only) ;; *) echo "Usage: stage-qwen-3.5.sh [--text-only]" >&2; exit 2 ;; esac
cd "$assets"
stage=$(mktemp -d .qwen-3.5-XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT

fetch_asset() {
    local source=$1 dest=$2 sha=$3
    if [[ -f "$dest" ]]; then
        printf '%s  %s\n' "$sha" "$dest" | sha256sum -c -
        return
    fi
    curl --fail --silent --show-error --location --retry 3 \
        "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/$revision/$source" -o "$stage/download"
    printf '%s  %s\n' "$sha" "$stage/download" | sha256sum -c -
    mv -- "$stage/download" "$dest"
}

fetch_asset "$name" "$name" "$digest"
if [[ "${1:-}" != --text-only ]]; then
    fetch_asset mmproj-F16.gguf "mmproj-$name" cd88edcf8d031894960bb0c9c5b9b7e1fea6ebee02b9f7ce925a00d12891f864
fi
