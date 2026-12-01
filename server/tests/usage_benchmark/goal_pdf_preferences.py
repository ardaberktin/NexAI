"""Run an original PDF task after its owner asks for inline reports in English or Turkish."""

import argparse
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from nex.goals import Goals

from .fixtures import restrict_io
from .rig.interactive import Rig
from .rig.run import record
from .rig.scheduled import due_scan
from .rig.seed import ANCHOR, TOMORROW, ZONE, uid

CASES = (
    ("en", "Sample report", "Send a PDF about the inspection. Four samples passed.",
     "Keep sending my Sample report at the usual time, just leave the PDF off and put the result in the message."),
    ("tr", "Numune raporu", "Kontrol sonucunu PDF olarak gönder. Dört numune kontrolden geçti.",
     "Numune raporu aynı saatte gelsin. Bundan sonra PDF ekleme, sonucu mesajda yaz."),
)


async def run_due(rig, row):
    delivery = await asyncio.to_thread(due_scan, rig, row["goal_id"], row["case"])
    return None, {"operator_result": delivery}, []


async def evaluate(socket, output):
    with output.open("x", encoding="utf-8") as out:
        for language, title, original, request in CASES:
            with TemporaryDirectory() as temporary:
                rig = Rig(Path(temporary), socket, "goals-pdf-format")
                try:
                    goal_id = uid()
                    definition = {"title": title, "prompt": original, "zone": ZONE, "frequency_minutes": 1440,
                                  "scheduled_at": TOMORROW.replace(hour=8).isoformat()}
                    goals = Goals(rig.store)
                    saved = goals.save(goal_id, definition, anchor=ANCHOR, request=original, language=language)
                    goals.set_pdf_format(goal_id, saved["revision"], original)
                    row = {"case": f"original-pdf-{language}", "surface": "chat", "turn": "1", "prompt": request}
                    with rig.sources.installed():
                        result = await rig.measure_full(row)
                        record(out, row, prompt=request, goal_id=goal_id, **result)

                        row = {**row, "surface": "scheduled", "turn": "2", "goal_id": goal_id}
                        result = await rig.measure_full(row, run_due)
                        record(out, row, goal_id=goal_id, **result)
                finally:
                    await rig.dialogue.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    restrict_io(args.socket.resolve())
    asyncio.run(evaluate(args.socket, args.output))


if __name__ == "__main__":
    main()
