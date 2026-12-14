"""Run one offline CPU render at a time and keep the result with its private request."""

import base64
import fcntl
import io
import os
import subprocess
import tempfile
from pathlib import Path

from .activity import activity

CREATED = {"status": "created", "attached": True, "width": 512, "height": 512}


def studio_assets(store):
    shared = getattr(store, "model_assets", store.root / "assets")
    return Path(os.environ.get("NEX_STUDIO_ASSETS", shared / "studio-v1"))


def render(assets, prompt):
    with tempfile.TemporaryDirectory(prefix="nex-render-") as directory:
        work = Path(directory)
        (work / "prompt.txt").write_text(prompt)
        command = [
            "/usr/bin/nice", "-n", "10", "/usr/bin/bwrap", "--unshare-all", "--die-with-parent",
            "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
            "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--ro-bind", assets / "sd", "/sd",
            "--ro-bind", assets / "dreamshaper.gguf", "/model.gguf", "--bind", work, "/out",
            "--clearenv", "--setenv", "LD_LIBRARY_PATH", "/sd",
        ]
        decoder = assets / "decoder.safetensors"
        if decoder.is_file():
            command.extend(["--ro-bind", decoder, "/decoder.safetensors"])
        command.extend([
            "--", "/sd/sd-cli", "-m", "/model.gguf", "--prompt-file", "/out/prompt.txt",
            "--sampling-method", "lcm", "--cfg-scale", "1", "--steps", "4", "-t", "4",
            "--disable-image-metadata", "-s", "-1", "-W", "512", "-H", "512", "-o", "/out/image.png",
        ])
        if decoder.is_file():
            command.extend(["--taesd", "/decoder.safetensors"])
        subprocess.run(command, timeout=155, check=True, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with (work / "image.png").open("rb") as output:
            content = output.read(1_500_001)
        if not content.startswith(b"\x89PNG\r\n\x1a\n") or len(content) > 1_500_000:
            raise ValueError("Invalid image output.")
        return content


def generate(store, identifier, prompt):
    assets = studio_assets(store)
    if not (assets / "sd/sd-cli").is_file() or not (assets / "dreamshaper.gguf").is_file():
        return {"status": "unavailable", "reason": "image_model_not_installed"}
    with activity(store, "image"):
        try:
            with (assets / "dreamshaper.gguf").open("rb") as model:
                fcntl.flock(model, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with store.privacy.transaction() as db:
                    if db.execute("SELECT 1 FROM generated_images WHERE request_id=?", (identifier,)).fetchone():
                        return CREATED
                content = render(assets, prompt)
                with store.privacy.transaction(write=True) as db:
                    saved = db.execute("INSERT INTO generated_images SELECT id,? FROM requests "
                                       "WHERE id=? AND state='working'", (content, identifier))
                    return CREATED if saved.rowcount else {"status": "expired"}
        except BlockingIOError:
            return {"status": "busy", "attached": False}
        except (OSError, ValueError, subprocess.SubprocessError):
            return {"status": "failed", "attached": False}


def generated(store, identifier):
    with store.privacy.transaction() as db:
        row = db.execute("SELECT png FROM generated_images JOIN requests ON id=request_id "
                         "WHERE request_id=? AND state IN ('ready','failed') "
                         "UNION ALL SELECT png FROM retained_images WHERE request_id=?",
                         (identifier, identifier)).fetchone()
    if row is None:
        raise LookupError("This image is no longer available.")
    return {"image": base64.b64encode(row[0]).decode("ascii")}


def thumbnail(encoded):
    from PIL import Image, ImageOps

    if not isinstance(encoded, str) or not encoded:
        raise ValueError("Choose a JPEG or PNG picture.")
    try:
        with Image.open(io.BytesIO(base64.b64decode(encoded, validate=True)), formats=("JPEG", "PNG")) as image:
            if max(image.size) > 2048:
                raise ValueError("Choose a smaller picture.")
            result = ImageOps.fit(ImageOps.exif_transpose(image).convert("RGB"), (384, 384))
            result.info.clear()
            buffer = io.BytesIO()
            result.save(buffer, "JPEG", quality=90)
            return buffer.getvalue()
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError("Choose a valid JPEG or PNG picture.") from error


def picture(store, changes=None):
    if changes is not None:
        if changes == {"reset": True}:
            value = None
        elif changes.keys() == {"image"}:
            value = thumbnail(changes["image"])
        else:
            raise ValueError("Choose a picture or reset it.")
        with store.privacy.transaction(write=True) as db:
            db.execute("DELETE FROM assistant_picture")
            if value:
                db.execute("INSERT INTO assistant_picture VALUES(1,?)", (value,))
    with store.privacy.transaction() as db:
        row = db.execute("SELECT jpeg FROM assistant_picture").fetchone()
    return {"image": base64.b64encode(row[0]).decode("ascii") if row else None}
