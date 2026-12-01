#!/usr/bin/env bash
# Run on an x86-64 Linux server to stage the live model artifacts and runtime.
set -euo pipefail
umask 077
src=$(cd "$(dirname "$0")" && pwd)
app="${NEX_LIVE_HOME:-$HOME/.local/share/nex-live}"
data="${NEX_DATA:?Set NEX_DATA to the initialized Nex archive directory}"
assets="$data/assets/live"
sherpa=https://github.com/k2-fsa/sherpa-onnx/releases/download
llama=https://github.com/ggml-org/llama.cpp/releases/download/b12359
asr=sherpa-onnx-nemotron-3.5-asr-streaming-0.6b-560ms-int8-2026-06-11
test -f "$data/access.json"
install -d -m 700 "$app" "$assets" "$assets/vulkan"
stage=$(mktemp -d "$assets/.stage.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT

fetch() {
    curl --fail --silent --show-error --location --retry 3 "$1" -o "$2"
    printf '%s  %s\n' "$3" "$2" | sha256sum --check
}
if [[ ! -x "$app/uv" ]]; then
    fetch https://github.com/astral-sh/uv/releases/download/0.13.8/uv-x86_64-unknown-linux-gnu.tar.gz "$stage/uv.tgz" \
        5acfd9177cfecf0bf87578f059728215ccc884388988f55f7a65041b57387d91
    tar xzf "$stage/uv.tgz" -C "$app" --strip-components=1 uv-x86_64-unknown-linux-gnu/uv
fi
if [[ ! -x "$app/venv/bin/python" ]]; then "$app/uv" venv --python 3.12 "$app/venv"; fi
python="$app/venv/bin/python"
"$app/uv" pip install --python "$python" --index https://download.pytorch.org/whl/cpu 'torch==2.7.1+cpu'
"$app/uv" pip install --python "$python" -r "$src/live-requirements.txt"

if [[ ! -f "$assets/nemotron/encoder.int8.onnx" ]]; then
    fetch "$sherpa/asr-models/$asr.tar.bz2" "$stage/asr.tar.bz2" c6bf5e0df765f9d5b43bc9e0536d4b4b3e7d40bdf5ecf13e45f134c51c05ae3a
    tar xjf "$stage/asr.tar.bz2" -C "$stage"
    mv "$stage/$asr" "$assets/nemotron"
fi
if [[ ! -f "$assets/kokoro-en-v0_19/model.onnx" ]]; then
    fetch "$sherpa/tts-models/kokoro-en-v0_19.tar.bz2" "$stage/kokoro.tar.bz2" 912804855a04745fa77a30be545b3f9a5d15c4d66db00b88cbcd4921df605ac7
    tar xjf "$stage/kokoro.tar.bz2" -C "$assets"
fi
if [[ ! -x "$assets/llama-b12359/llama-server" ]]; then
    fetch "$llama/llama-b12359-bin-ubuntu-x64.tar.gz" "$stage/llama.tgz" 0bc1f091e8916102b6d8f2cf944233a620e90a0f856c72d0ce41150c65c2e72e
    tar xzf "$stage/llama.tgz" -C "$assets"
fi
if [[ "${NEX_STAGE_VULKAN:-0}" == 1 && ! -x "$assets/vulkan/llama-b12359/llama-server" ]]; then
    fetch "$llama/llama-b12359-bin-ubuntu-vulkan-x64.tar.gz" "$stage/llama-vulkan.tgz" 19b60f00395a3f4954e46a5037695bc1d843404fc9d3124f82a612ecd8fbe9f0
    tar xzf "$stage/llama-vulkan.tgz" -C "$assets/vulkan"
fi
selected=""
if [[ -f "$data/live-model" ]]; then selected=$(<"$data/live-model"); fi
if [[ "$selected" == gemma || "$selected" == qwen ||
      ( "$selected" != qwen-3.5-4b && -f "$assets/gemma-3-4b-it-qat-Q4_0.gguf" ) ]]; then
    bash "$src/stage-gemma.sh"
else
    bash "$src/stage-qwen-3.5.sh"
fi
HF_HOME="$assets/hf" HF_HUB_DISABLE_TELEMETRY=1 "$python" "$src/stage_ema.py"
HF_HOME="$assets/hf" HF_HUB_OFFLINE=1 "$python" -c 'from ema_lightning import EMA; EMA(device="cpu").say("Hazırım.")'
bash "$src/stage-room-context.sh"
