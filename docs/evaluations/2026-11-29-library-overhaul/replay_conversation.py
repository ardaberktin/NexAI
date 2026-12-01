"""Exercise the production quantity writer on English and Turkish conversations using a local socket."""

import argparse
import asyncio
import json
from pathlib import Path

from nex.conversation.quantity_comparison import CURRENT_QUANTITIES, quantity_task
from nex.goal_writing import json_object, model_messages
from nex.live.dialogue import Dialogue
from usage_benchmark.fixtures import restrict_io

CONTROLS = (
    ("club", "Where could we meet on Saturday?", "A picnic by the lake or a board game at the community center.",
     "Which is easier if it rains?", "en", True),
    ("repeat-tr", "Beşten bire geri say.", "Beş, dört, üç, iki, bir.", "Şimdi üçten bire geri say.", "tr", True),
    ("boards", "The left board weighs 25 grams and the right weighs 40. Which is heavier?", "The right board is heavier.",
     "I reweighed the left board. It is 50 grams. Which is heavier now?", "en", False),
    ("amounts-tr", "Bir defter 90 lira, bir kitap 120 lira. Hangisi daha pahalı?", "Kitap daha pahalı.",
     "Defter şimdi 135 lira. Hangisi daha pahalı?", "tr", False),
    ("length", "The route by the river takes 30 minutes and the park route takes 20. Which route is shorter?",
     "The park route is shorter.", "The river route now takes only 15 minutes. Which is shorter?", "en", False),
    ("height-tr", "Mavi raf 80 santimetre, gri raf 110 santimetre. Hangisi daha yüksek?", "Gri raf daha yüksek.",
     "Mavi rafı tekrar ölçtüm, 125 santimetre. Şimdi hangisi daha yüksek?", "tr", False),
    ("weight-tr", "Sarı çanta 12 kilo, mor çanta 7 kilo. Hangisi daha hafif?", "Mor çanta daha hafif.",
     "Sarı çanta yalnızca 5 kiloymuş. Hangisi daha hafif?", "tr", False),
    ("missing", "I bought a jar and a metal box. Which holds more?", "Their capacities depend on their dimensions.",
     "I measured my jar as one litre. Which of my two containers holds more?", "en", False),
)


async def answer_case(dialogue, case):
    name, question, answer, latest, language, spoken = case
    source = {"earlier_question": question, "latest_request": latest, "requested_language": language}
    decisions = []

    async def select(messages, tokens):
        response = await dialogue.complete(dialogue.local, messages, tokens, temperature=0, thinking=False)
        decisions.append(json_object(response or "").get("evidence"))
        return response

    guidance, data = await quantity_task(source, spoken, select, answer)
    choice, = decisions
    result = await dialogue.complete(dialogue.local, model_messages(guidance, data),
                                     180 if spoken else 420, temperature=0, thinking=False)
    return {"case": name, "previous_answer": answer, **source, "spoken": spoken,
            "evidence": choice, "used_owner_measurements": guidance == CURRENT_QUANTITIES, "answer": result}


async def replay(args):
    device = {(r["case"], str(r["turn"])): r for r in map(json.loads, args.device.read_text().splitlines())}
    cases = (
        ("cooking", "Hey Nex, what are two things we could cook with carrots?",
         device["voice-attention", "2"]["reply"]["text"], "Which one is faster?", "en", True),
        ("count", "Nex, count backwards from five.", device["voice-watch", "1"]["reply"]["text"],
         "Now do that from three.", "en", True),
        *CONTROLS,
    )
    restrict_io(args.socket.resolve())
    dialogue = Dialogue(None, args.socket.resolve(), None)
    try:
        with args.output.open("x", encoding="utf-8") as out:
            for case in cases:
                print(json.dumps(await answer_case(dialogue, case), ensure_ascii=False), file=out, flush=True)
    finally:
        await dialogue.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("--socket", "--device", "--output"):
        parser.add_argument(argument, type=Path, required=True)
    asyncio.run(replay(parser.parse_args()))
