"""Render once, then prepare matching avatar styles without saving drafts or prompts."""

import base64
import io
import subprocess

from . import images


def preview(store, prompt, problem):
    try:
        with images.renderer(store) as assets:
            if assets is None:
                raise problem(503, "The local image model is not installed on Excalibur.")
            content = images.render(assets, f"{prompt}, solo, centered avatar portrait, "
                                           "head and shoulders, balanced margins, simple background")
        return {"previews": variants(content)}
    except BlockingIOError as exc:
        raise problem(429, "The local image model is busy. Try again shortly.") from exc
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise problem(503, "The local image model could not create a preview.") from exc


def variants(content):
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps

    with Image.open(io.BytesIO(content), formats=("PNG",)) as source:
        portrait = ImageOps.fit(source.convert("RGB"), (384, 384), method=Image.Resampling.LANCZOS)
    portrait.info.clear()
    tone = ImageOps.autocontrast(portrait.convert("L"), cutoff=1)
    dusk = ImageOps.colorize(tone, black="#141331", mid="#b24b79", white="#ffe0a1")
    pixel = portrait.resize((48, 48), Image.Resampling.BOX).quantize(colors=32)
    pixel = pixel.convert("RGB").resize(portrait.size, Image.Resampling.NEAREST)
    flat = ImageEnhance.Color(portrait.filter(ImageFilter.MedianFilter(5))).enhance(1.45)
    lines = tone.filter(ImageFilter.GaussianBlur(1)).filter(ImageFilter.FIND_EDGES)
    ink = Image.composite(Image.new("RGB", portrait.size, "#191829"), ImageOps.posterize(flat, 3),
                          lines.point(lambda value: min(255, max(0, value - 12) * 10)))
    return [option("original", portrait), option("ink", ink), option("pixel", pixel), option("dusk", dusk)]


def option(style, image):
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=95)
    return {"style": style, "image": base64.b64encode(buffer.getvalue()).decode("ascii")}
