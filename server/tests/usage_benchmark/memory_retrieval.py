"""Score private fact recall against a disposable multilingual archive, without network access."""

import argparse
import json
import os
import socket
import sys
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from nex.active_memory import ActiveMemory
from nex.store import Store

# Subjects and distractors are mixed across languages. Expected keys never go into the query.
EXAMPLES = (
    ("Bisiklet", "Her sabah işe sürdüğüm bisikletimin adı Mercan.", "What did I name my bicycle?"),
    ("Anahtar", "Yedek ev anahtarım kırmızı saksının altında.", "Where did I put the spare house key?"),
    ("Kahvaltı", "Kahvaltıda en çok tarçınlı yulaf ezmesi severim.", "What do I like to eat for breakfast?"),
    ("Spor", "Pazar günü yüzme antrenmanım var.", "Which sport do I practise on Sunday?"),
    ("Rail pass", "My railway discount card lives in the blue folder.", "Tren indirim kartımı nereye koydum?"),
    ("Gardening", "I water the orchids every Thursday evening.", "Orkidelerimi ne zaman suluyorum?"),
    ("Instrument", "I practise cello after dinner.", "Akşam yemeğinden sonra hangi çalgıyı çalıyorum?"),
    ("Astronomy", "My telescope is stored in my sister's garage.", "Teleskobumu nerede saklıyorum?"),
    ("Ceramics", "The pottery class meets on the second Tuesday.", "When is my clay workshop?"),
    ("Atlas-Zircon", "The violet ticket belongs to project Atlas-Zircon.", "Atlas-Zircon"),
)
RECENT = 605
HOLDOUT = (
    ("Gece treni", "Gece treninde alt ranza için rezervasyon yaptım.", "Which berth did I book for the overnight train?"),
    ("Greenhouse", "The greenhouse spare key is with our neighbour Elif.", "Seranın yedek anahtarı kimde?"),
    ("Okuma grubu", "Roman kulübümüz kütüphanenin çatı katında toplanır.", "Where does my fiction club meet?"),
    ("Climbing", "My climbing shoes are in a yellow tote by the door.", "Tırmanış ayakkabılarımı hangi çantaya koydum?"),
    ("Viyola", "Viyola dersim cuma akşamına taşındı.", "When was my viola lesson moved to?"),
    ("Studio mail", "Paper invoices for the studio go into the teal tray.", "Atölye faturalarını nereye bırakıyorum?"),
)
DISTRACTORS = (
    "The packed blue suitcase contains a paper railway timetable.",
    "Bahçe kapısının kolunu perşembe günü onardık.",
    "Our reading list includes a new book about ice climbing.",
    "Koro provasından önce çantamı stüdyoya bırakıyorum.",
    "The spare violin bow is stored beside my music folder.",
    "Bring a copy of the museum invoice to the Tuesday workshop.",
)
TRANSFER = (
    ("Dikiş", "Atölyenin yedek makası en üst raftaki ahşap kutuda.", "Where are the spare studio scissors?"),
    ("Choir practice", "Our choir rehearses in the basement of the old post office.", "Koro provalarımız hangi binada yapılıyor?"),
    ("Misafir", "Konuklarım için kafeinsiz kahveyi cam kavanozda saklıyorum.", "What do I offer guests who avoid caffeine?"),
    ("Tide pools", "My marine biology field trip leaves from Beacon pier.", "Deniz biyolojisi gezisi için nereden yola çıkıyoruz?"),
    ("Otopark", "Abonelik park kartım mor cüzdanın iç cebinde.", "Where is my parking pass?"),
    ("Bike repairs", "Leila at the corner shop repairs my bicycle brakes.", "Bisikletimin frenlerini kim tamir ediyor?"),
)


def run(corpus="original"):
    with TemporaryDirectory() as directory:
        store = Store(Path(directory), 0, 2**24)
        memory = ActiveMemory(store)
        examples = {"original": EXAMPLES, "related": HOLDOUT, "transfer": TRANSFER}[corpus]
        for key, content, _ in examples:
            memory.upsert(key, content, sync_markdown=False)
        for i in range(RECENT):
            content = (f"The amber packing slip for delivery {i} is filed." if corpus == "original"
                       else DISTRACTORS[i % len(DISTRACTORS)])
            memory.upsert(f"Shipping sample {i}", content,
                          sync_markdown=False)
        with store.connect() as db:
            db.execute("UPDATE memory_facts SET updated='2020-01-01' WHERE display_key NOT LIKE 'Shipping sample %'")
        rows = []
        for key, _, question in examples:
            times = []
            for _ in range(3):
                start = perf_counter_ns()
                results = memory.recall(question, limit=5)
                times.append(round((perf_counter_ns() - start) / 1_000_000, 2))
            keys = [item["key"] for item in results]
            rows.append({"question": question, "expected": key, "returned": keys,
                         "rank": keys.index(key) + 1 if key in keys else None, "median_ms": median(times)})
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path)
    parser.add_argument("--corpus", choices=("original", "related", "transfer"), default="original")
    args = parser.parse_args()
    if args.model_dir:
        os.environ["NEX_MEMORY_MODEL_DIR"] = str(args.model_dir.resolve())

    def local_only(event, values):
        if event == "socket.connect" and values[0].family != socket.AF_UNIX:
            raise PermissionError("Network disabled in the recall matrix")

    sys.addaudithook(local_only)
    print(json.dumps(run(args.corpus), ensure_ascii=False, indent=2))
