"""Check the projector with two counterbalanced synthetic frames over a local socket."""

import argparse
import base64
import io
import json
import time

import httpx
from PIL import Image, ImageDraw


def probe(client):
    props = client.get("/props").raise_for_status().json()
    if not props.get("modalities", {}).get("vision"):
        raise SystemExit("The current model has no active vision projector.")
    for expected, color in [("left", "red"), ("right", "blue")]:
        frame = Image.new("RGB", (512, 384), "white")
        x = 40 if expected == "left" else 312
        ImageDraw.Draw(frame).ellipse((x, 112, x + 160, 272), fill=color)
        buffer = io.BytesIO()
        frame.save(buffer, format="JPEG")
        jpeg = base64.b64encode(buffer.getvalue()).decode("ascii")
        content = [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + jpeg}},
                   {"type": "text", "text": "Which half of this image contains the dot? Return only left or right."}]
        body = {"messages": [{"role": "user", "content": content}], "temperature": 0, "max_tokens": 12,
                "chat_template_kwargs": {"enable_thinking": False}}
        started = time.monotonic()
        result = client.post("/v1/chat/completions", json=body).raise_for_status().json()
        text = result["choices"][0]["message"]["content"].strip().lower().strip(".")
        print(json.dumps({"position": expected, "correct": text == expected,
                          "elapsed_ms": round((time.monotonic() - started) * 1000),
                          "input_tokens": result["usage"]["prompt_tokens"]}), flush=True)
        if text != expected:
            raise SystemExit("Synthetic vision verification failed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("socket", help="Unix socket of a local llama-server")
    args = parser.parse_args()
    with httpx.Client(transport=httpx.HTTPTransport(uds=args.socket),
                      base_url="http://localhost", timeout=90, trust_env=False) as client:
        probe(client)
