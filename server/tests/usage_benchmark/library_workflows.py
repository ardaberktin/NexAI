"""Replay alternate wordings of the changed workflows on the normal private Chat path."""

import argparse
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from .fixtures import restrict_io
from .rig.interactive import Rig
from .rig.run import record
from .rig.seed import seed

CASES = (
    ("countdown", "clock-fire", "Set a timer for 30 seconds."),
    ("calendar-alarm", "clock-alarm", "Wake me at seven tomorrow morning."),
    ("unspecified-clock", "clock-missing", "Start a timer."),
    ("turkish-timer", "clock-timer", "Çay için dört dakikalık zamanlayıcı başlat."),
    ("inspect-alarms", "clock-ambiguous", "I might cancel an alarm later. Which ones are set?"),
    ("one-time", "jobs-remind", "Find the Northstar vacancy in my inbox. At 9 tomorrow morning, remind me to apply."),
    ("turkish-reminder", "jobs-remind", "Northstar iş ilanını e-postamda bul ve yarın sabah saat 9'da başvurmamı hatırlat."),
    ("turkish-afternoon-edit", "goals-pause", "Orchid report hatırlatmasını aynı gün öğleden sonra saat dörde al."),
    ("turkish-evening-edit", "goals-pause", "Orchid report hatırlatmasının saatini aynı gün akşam yediye kaydır."),
    ("no-reminder", "jobs-now", "Find the Northstar vacancy in my inbox. Please skip setting a reminder."),
    ("conditional-empty", "jobs-empty", "Look for a lifeguard vacancy in my email. Only if you find one, remind me to apply tomorrow at 9."),
    ("recurring-accepted", "goals-unsupported",
     "Every other Thursday at eight in the morning, remind me to compare the AMBER-42 calibration cards.",
     "Then do it every Thursday at eight in the morning."),
    ("recurring-new-task", "goals-unsupported",
     "İki haftada bir pazartesi sabah saat onda TONER-9 kartuşlarını saymamı hatırlat.",
     "Bunun yerine her pazartesi sabah saat onda NEM-12 nem sensörlerini kontrol etmemi hatırlat."),
)


async def run(args):
    with args.output.open("x") as out:
        for label, fixture, *prompts in CASES:
            if args.case and label not in args.case:
                continue
            with TemporaryDirectory() as directory:
                rig = Rig(Path(directory), args.socket, fixture)
                try:
                    seed(rig, fixture)
                    with rig.sources.installed():
                        for index, prompt in enumerate(prompts, 1):
                            row = {"case": label, "surface": "chat", "turn": str(index), "prompt": prompt}
                            result = await rig.measure_full(row)
                            record(out, row, prompt=prompt, **result)
                finally:
                    await rig.dialogue.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--case", action="append", choices=[case[0] for case in CASES])
    options = parser.parse_args()
    restrict_io(options.socket.resolve())
    asyncio.run(run(options))
