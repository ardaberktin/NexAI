"""Follow the source page and a displayed link through Chat and post-recognition Live."""

import argparse
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from nex.browser_tool import inspect_page
from nex.web_transport import WebReadError

from .fixtures import restrict_io
from .rig.interactive import Rig
from .rig.providers import Sources
from .rig.run import record
from .rig.seed import seed

PAGE = "https://lumen.example.org/open-house"
PROGRAM = "https://lumen.example.org/program"
HTML = {
    PAGE: ('<title>Lumen open house</title><p>The open house is in room C14. Doors open at 10:00. '
           'The demonstration begins at 11:00.</p><a href="/program">Program</a>'),
    PROGRAM: "<title>Program</title><p>Doors open at 10:00. The public door code is AMBER-17.</p>",
}
PROMPTS = {
    "chat": (f"Open {PAGE} in the browser and tell me the room.", "List the links on that page.",
             "Search that page for the word demonstration. What time is listed?",
             "Now open the Program link you listed and tell me the public door code."),
    "live": (f"{PAGE} sayfasını tarayıcıda aç. Etkinlik hangi odada?", "Bu sayfadaki bağlantıları ve adreslerini göster.",
             "Aynı sayfada demonstration sözcüğünü ara. Hangi saati veriyor?",
             "Listelediğin Program bağlantısını aç ve giriş kodunu söyle."),
}


def rendered_html(url):
    if url not in HTML:
        raise WebReadError("Page absent from fixture")
    return HTML[url]


class RenderedSources(Sources):
    def browser(self, url, **options):
        self.ledger.append({"browser": url, **options})
        return inspect_page(url, **options)


async def run(socket, output):
    with output.open("x", encoding="utf-8") as out:
        for surface, prompts in PROMPTS.items():
            with TemporaryDirectory() as directory:
                rig = Rig(Path(directory), socket, "browser-page")
                try:
                    rig.sources = RenderedSources(rig.store, rig.case)
                    seed(rig, "browser-page")
                    with rig.sources.installed(), patch("nex.browser_tool._render_dom_chromium", side_effect=rendered_html):
                        for number, prompt in enumerate(prompts, 1):
                            row = {"case": "browser-references", "surface": surface, "turn": str(number), "prompt": prompt}
                            record(out, row, prompt=prompt, **await rig.measure_full(row))
                finally:
                    await rig.dialogue.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    restrict_io(args.socket.resolve())
    asyncio.run(run(args.socket, args.output))
