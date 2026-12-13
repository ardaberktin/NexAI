#!/usr/bin/env bash
# Ubuntu 24.04 x86-64. Run in the archive environment after installing requirements-studio.txt.
set -euo pipefail
umask 077
assets="${NEX_STUDIO_ASSETS:-${NEX_DATA:?Set NEX_DATA to the initialized archive}/assets/studio-v1}"
mkdir -p "$assets"
cd "$assets"
stage=$(mktemp -d .stage.XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT

fetch_asset() {
    local source=$1 destination=$2 sha=$3
    if [[ ! -f "$destination" ]]; then
        curl --fail --silent --show-error --location --retry 3 "$source" -o "$stage/download"
        printf '%s  %s\n' "$sha" "$stage/download" | sha256sum -c -
        mv "$stage/download" "$destination"
    fi
    printf '%s  %s\n' "$sha" "$destination" | sha256sum -c -
}

fetch_asset https://github.com/leejet/stable-diffusion.cpp/releases/download/master-1242-627d257/sd-master-627d257-bin-Linux-Ubuntu-24.04-x86_64.zip \
    sd.zip 89b774e03cd2aeb792ac250a985a5b8528495e5afeda1bed382a311211a8ea6f
if [[ ! -x sd/sd-cli ]]; then
    unzip -q sd.zip -d "$stage/sd"
    test -x "$stage/sd/sd-cli"
    mv -T "$stage/sd" sd
fi
fetch_asset https://huggingface.co/acojaco/dreamshaper-lcm-gguf/resolve/0c0cc988773d38a5b86746295515caa459961b17/LCM_Dreamshaper_v7_fp16-q5_1.gguf \
    dreamshaper.gguf aa6ce9a6f6eb6716f6b36deab8d0599b110ac4d78402d9ca011ba80b2a64a712
fetch_asset https://huggingface.co/madebyollin/taesd/resolve/main/diffusion_pytorch_model.safetensors \
    decoder.safetensors db169d69145ec4ff064e49d99c95fa05d3eb04ee453de35824a6d0f325513549
PLAYWRIGHT_BROWSERS_PATH="$PWD/browser" python3.12 -m playwright install chromium --only-shell
