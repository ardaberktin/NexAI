"""Replay alternate wordings of the changed workflows on the normal private Chat path."""

import argparse
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from .fixtures import restrict_io
from .rig.interactive import Rig
from .rig.run import record
from .rig.seed import seed, uid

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
    ("recurring-missing-task", "goals-unsupported", "The potting soil in the shed got wet.",
     "Every Wednesday at nine, please."),
    ("recurring-source-condition", "goals-unsupported",
     ("Using only my local notebook, every other Friday at noon, check its pressure entry and remind me "
      "to call maintenance only when it is below 40."), "Let's do it every Friday at noon."),
    ("recurring-public-offer", "offered-reminder", "Yes, please do that every Thursday at eight in the morning."),
    ("recurring-unaccepted-offer", "offered-reminder", "No thanks. I just wanted to talk about my garden."),
    ("revised-index", "dialogue-correction",
     "The archive has a label XENON and one called LILAC. Which comes last in an alphabetical index?",
     "Rename XENON to ACORN. Which comes last now?"),
    ("turkish-index", "dialogue-correction",
     "The labels are Çam and Dut. In Turkish alphabetical order, which comes first? Answer in English.",
     "Change Dut to Ceviz. Which comes first in the Turkish alphabet now? Answer in English."),
    ("revised-distance", "dialogue-correction",
     "The river route takes 30 minutes and the park route takes 20. Which route is shorter?",
     "The river route now takes only 15 minutes. Which is shorter?"),
    ("workshop-count", "dialogue-correction", "Fourteen students are coming to our workshop.",
     "Another three signed up. How many are coming now?"),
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
                    if fixture == "offered-reminder":
                        rig.history.remember("mac", "open", uid(), "My seedlings wilt in the heat. Keep this to my home garden.",
                                             {"engine": "local_model", "text": "Would you like a reminder to check the seedlings?"})
                    with rig.sources.installed():
                        for index, prompt in enumerate(prompts, 1):
                            row = {"case": label, "surface": "chat", "turn": str(index), "prompt": prompt}
                            result = await rig.measure_full(row)
                            if label == "recurring-source-condition":
                                with rig.store.connect() as db:
                                    result["worker_requests"] = [item[0] for item in db.execute(
                                        "SELECT original_request FROM goals ORDER BY id")]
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
