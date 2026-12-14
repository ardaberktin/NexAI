#!/usr/bin/env bash
# Prepare an isolated, local CPU worker. Never install a projector into the live model catalog.
set -euo pipefail
umask 077
assets="${NEX_DATA:?Set NEX_DATA to the initialized Nex archive directory}/assets"
case "${1:-}" in
    4b)
        model=Qwen3.5-4B
        revision=e87f176479d0855a907a41277aca2f8ee7a09523
        weights=00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4
        projector=cd88edcf8d031894960bb0c9c5b9b7e1fea6ebee02b9f7ce925a00d12891f864
        ;;
    0.8b)
        model=Qwen3.5-0.8B
        revision=6ab461498e2023f6e3c1baea90a8f0fe38ab64d0
        weights=bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517
        projector=56e4c6cfe73b0c82e3e82bc518d7591997e61d81f723fc41a586f4fa69ea2453
        ;;
    *) echo 'Usage: stage-camera-model.sh 4b|0.8b' >&2; exit 2 ;;
esac
mkdir -p "$assets/vision"
cd "$assets/vision"
stage=$(mktemp -d .vision-XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT
fetch() {
    local source=$1 dest=$2 digest=$3
    if [[ -e "$dest" ]]; then
        printf '%s  %s\n' "$digest" "$dest" | sha256sum -c -
        return
    fi
    if [[ -f "$assets/live/$dest" ]]; then
        cp --reflink=auto "$assets/live/$dest" "$stage/download"
    else
        curl --fail --silent --show-error --location --retry 3 \
            "https://huggingface.co/unsloth/$model-GGUF/resolve/$revision/$source" -o "$stage/download"
    fi
    printf '%s  %s\n' "$digest" "$stage/download" | sha256sum -c -
    mv -- "$stage/download" "$dest"
}
name="$model-Q4_K_M.gguf"
fetch "$name" "$name" "$weights"
fetch mmproj-F16.gguf "mmproj-$name" "$projector"
