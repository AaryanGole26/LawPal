"""Write the small data files the website bundles, from the same source as the API.

    python corpus/export.py

refresh.py runs this too, and a test fails if the copies fall out of step.
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
TARGET = HERE.parent.parent / "App" / "project" / "src" / "data"


def _read(name):
    return json.loads((HERE / name).read_text(encoding="utf-8"))


def build():
    catalogue, mapping = _read("catalogue.json"), _read("old_new.json")
    topics = _read("topics.json")
    short = {code: meta["short"] for code, meta in catalogue.items()}

    codes = {}
    for old, table in mapping.items():
        sections = {}
        for number, entry in table["sections"].items():
            row = {"t": entry["title"], "to": [[i["n"], i["s"], i["title"]] for i in entry["to"]]}
            if entry.get("note"):
                row["note"] = entry["note"]
            sections[number] = row
        codes[old] = {"short": short[old], "new": table["new"], "newShort": short[table["new"]], "sections": sections}
    offences = {p: [[o["cognizable"], o["bailable"], o["triable_by"], o["punishment"]] for o in items] for p, items in _read("offences.json").items()}

    return {
        "converter.json": {"codes": codes, "offences": offences},
        "topics.json": [{"id": t["id"], "label": t["label"], "group": t["group"], "starter": t["starter"]} for t in topics["topics"]],
        "modes.json": [{k: m[k] for k in ("id", "label", "title", "blurb", "placeholder", "groups", "defaults")} for m in _read("modes.json")],
        "updates.json": [
            {**{k: u[k] for k in ("id", "date", "status", "title", "summary", "source")},
             "affects": [{"act": a["act"], "short": short[a["act"]], "sections": a.get("sections", [])} for a in u["affects"]]}
            for u in sorted(_read("updates.json"), key=lambda u: u["date"] if len(u["date"]) > 4 else f"{u['date']}-12-31", reverse=True)
        ],
        "corpus.json": {**_read("manifest.json"), "help": topics["help"]},
    }


def dump(payload):
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"


def main():
    TARGET.mkdir(parents=True, exist_ok=True)
    for name, payload in build().items():
        (TARGET / name).write_text(dump(payload), encoding="utf-8")
        print(f"{name}: {(TARGET / name).stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
