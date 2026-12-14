#!/usr/bin/env bash
# Explicit operator action only. Never invoked by the recorder or live service.
set -euo pipefail
umask 077
dest="${1:?Provide a private, writable Nex assets directory}/faces"
revision=48b10fa505aeb51fbd127fc60a5c660040e823b7
mkdir -p "$dest"
temp=$(mktemp -d "$dest/.staging.XXXXXX")
trap 'rm -rf "$temp"' EXIT
fetch() {
    local url=$1 name=$2 expected=$3
    curl --fail --location --proto '=https' --proto-redir '=https' --retry 2 -o "$temp/$name" "$url"
    printf '%s  %s\n' "$expected" "$temp/$name" | shasum -a 256 -c -
}
assets="https://media.githubusercontent.com/media/opencv/opencv_zoo/$revision/models"
licenses="https://raw.githubusercontent.com/opencv/opencv_zoo/$revision/models"
fetch "$licenses/face_detection_yunet/LICENSE" LICENSE-YuNet c83b8120c50ccbd4c4f96edf53141bdd566ebb8f8e9227e415326aa1b1aba958
fetch "$licenses/face_recognition_sface/LICENSE" LICENSE-SFace cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30
fetch "$assets/face_detection_yunet/face_detection_yunet_2023mar.onnx" yunet.onnx 8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4
fetch "$assets/face_recognition_sface/face_recognition_sface_2021dec.onnx" sface.onnx 0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79
mv "$temp"/{LICENSE-*,*.onnx} "$dest/"
