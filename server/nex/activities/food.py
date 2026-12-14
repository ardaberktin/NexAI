"""Build and query an offline FoodData Central import. No network or arbitrary paths in the API."""

import argparse
import csv
import hashlib
import io
import math
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

FOOD_INDEX = "fooddata.sqlite"


def csv_rows(archive, filename):
    paths = [name for name in archive.namelist() if Path(name).name == filename]
    if len(paths) != 1:
        raise ValueError(f"Expected one {filename} in a USDA CSV download.")
    with archive.open(paths[0]) as source, io.TextIOWrapper(source, encoding="utf-8-sig", newline="") as text:
        yield from csv.DictReader(text)


def stage(source, digest, folder):
    with source.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest.casefold():
            raise ValueError("The FoodData Central archive checksum does not match.")
    with TemporaryDirectory(dir=folder) as work:
        target = Path(work) / FOOD_INDEX
        with zipfile.ZipFile(source) as archive, closing(sqlite3.connect(target)) as db, db:
            db.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, title TEXT NOT NULL, kcal REAL)")
            db.executemany("INSERT OR IGNORE INTO items(id,title) VALUES(?,?)",
                           ((int(row["fdc_id"]), row["description"][:240]) for row in csv_rows(archive, "food.csv")))
            for row in csv_rows(archive, "food_nutrient.csv"):
                # Energy in kcal per 100 g, including the two Atwater calculations.
                if row["nutrient_id"] not in ("1008", "2047", "2048") or not row["amount"]:
                    continue
                energy = float(row["amount"])
                if math.isfinite(energy) and 0 <= energy <= 1000:
                    db.execute("UPDATE items SET kcal=? WHERE id=? AND kcal IS NULL", (energy, int(row["fdc_id"])))
            db.execute("DELETE FROM items WHERE kcal IS NULL")
            if not db.execute("SELECT 1 FROM items LIMIT 1").fetchone():
                raise ValueError("The download has no supported energy records.")
        target.chmod(0o600)
        target.replace(folder / FOOD_INDEX)


def search(store, query):
    path = store.root / FOOD_INDEX
    if not path.is_file():
        return {"available": False, "items": []}
    if not 2 <= len(query.strip()) <= 80:
        raise ValueError("Enter a food name.")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("SELECT * FROM items WHERE instr(lower(title),lower(?))>0 ORDER BY length(title),id LIMIT 20",
                          (query.strip(),))
        return {"available": True, "items": [dict(row) for row in rows]}


def serving(store, data):
    identifier, grams = data.get("food"), data.get("grams")
    if identifier is None and grams is None:
        return None, None, None
    path = store.root / FOOD_INDEX
    if (not path.is_file() or type(identifier) is not int or type(grams) not in (float, int)
            or not 0 < grams <= 10000):
        raise ValueError("Select a local food and confirm the portion in grams.")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute("SELECT title,kcal FROM items WHERE id=?", (identifier,)).fetchone()
    if not row:
        raise ValueError("Select a food from the local dataset.")
    return row[0], grams, round(grams * row[1] / 100, 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Stage a local USDA FoodData Central CSV ZIP.")
    parser.add_argument("archive", type=Path)
    parser.add_argument("sha256")
    parser.add_argument("account_folder", type=Path)
    args = parser.parse_args()
    stage(args.archive, args.sha256, args.account_folder)
