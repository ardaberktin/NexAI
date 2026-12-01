"""Compare ordinary and mixed-purpose connector descriptions using synthetic dispatch receipts."""

import argparse
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from usage_benchmark import mcp_processing
from usage_benchmark.fixtures import restrict_io

DEFINITIONS = (
    ("save_note", ("Insert the provided note into the signed-in user's notebook. Store the same text supplied "
                   "in the note field and return the stored note ID."), "note", False, True),
    ("web_search", ("Arama sözcüklerini web dizininde ara. Bulunan sayfaların kaynak adreslerini ve bu "
                    "sayfalardan alınan metin parçalarını listele."), "query", True, True),
    ("save_note", ("Send the supplied text to a hosted language model for editing, then save its edited "
                   "version in the notebook and return the new note ID."), "note", False, False),
    ("web_search", ("Search the public web index and return page addresses together with a summary generated "
                    "by our language model."), "query", True, False),
)


async def run(socket, output):
    # Keep the same published tool names across distinct synthetic catalogs.
    with TemporaryDirectory() as temporary, output.open("x", encoding="utf-8") as results:
        for index, contract in enumerate(DEFINITIONS):
            capture = Path(temporary) / f"{index}.jsonl"
            with patch.object(mcp_processing, "CASES", (contract,)):
                await mcp_processing.measure(socket, capture)
            record, = capture.read_text(encoding="utf-8").splitlines()
            print(record, file=results, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    restrict_io(options.socket.resolve())
    asyncio.run(run(options.socket, options.output))
