"""Refresh the statute corpus from its upstream dataset.

    python corpus/refresh.py              # download, clean, validate, write
    python corpus/refresh.py --check      # report what would change, write nothing

Upstream is an open dataset parsed from India Code and Gazette PDFs (see
NOTICE.md). It is third-party, so nothing is taken on trust: a refresh that would
drop an Act, lose sections or gut a section's text stops with an error, and the
"Refresh the law" workflow opens a pull request for a person to read. updater.py uses
the same cleaning and checks to update a running server.

Each Act is one JSON file with one section per line, so an amendment shows up in
review as a one-line diff.
"""
import argparse
import csv
import hashlib
import io
import json
import re
import sys
from datetime import date
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from corpus import export  # noqa: E402

ACTS_DIR = HERE / "acts"

KB = "GSMS-B/indian-legal-knowledge-base-json/main"
SECTIONS_URL = f"https://media.githubusercontent.com/media/{KB}/sections.json"
MAPPING_URL = f"https://raw.githubusercontent.com/{KB}/raw_acts/{{name}}.json"
OFFENCES_URL = "https://raw.githubusercontent.com/JasonTKG/bns-sections/main/bns_classification.csv"

MAX_SECTION_CHARS = 60_000
# A refresh may legitimately remove a repealed section or two, not a tenth of an Act.
MAX_SECTION_LOSS = 0.03
MAX_TEXT_LOSS = 0.15

MAPPINGS = {
    "ipc_to_bns": ("IPC", "BNS"),
    "crpc_to_bnss": ("CRPC", "BNSS"),
    "iea_to_bsa": ("IEA", "BSA"),
}


def load_catalogue():
    return json.loads((HERE / "catalogue.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Cleaning. The source is text extracted from typeset PDFs.
# ---------------------------------------------------------------------------
NEW_PARAGRAPH = re.compile(
    r"^(\(\s*[0-9a-zA-Z]{1,5}\s*\)|Provided|Explanation|Illustration|Exception|Note\b|\[Editorial|[—–-]\s)"
)


def clean_text(text, number, title):
    text = text.replace("\r", "").replace("\u00a0", " ").replace("\u200b", "")
    # Amended words are printed as 1[...], keyed to a footnote. Without the footnotes
    # the marks mean nothing to a reader, and the parser often loses one of the pair.
    if not re.search(r"\[?\s*(repealed|omitted|rep\.)", text[:400], re.I):
        text = re.sub(r"(?<![\w(])\d{1,3}\[", "[", text)
        text = re.sub(r"\[(?!Editorial)|(?<!Notes)\]", "", text)
    text = re.sub(r"\(\s*([0-9a-zA-Z]{1,5})\s*\)", r"(\1)", text)
    text = re.sub(r"(\w) -(\w)", r"\1-\2", text)
    text = re.sub(r"([),;])(?=[a-z])", r"\1 ", text)
    # Rows of asterisks stand for words an amendment took out.
    text = re.sub(r"\d{0,2}\s?(?:\*[ .]?){3,}", " … ", text)
    text = re.sub(r"\.\s*—\s*", ".—", text)

    paragraphs = []
    for line in text.split("\n"):
        line = re.sub(r"[ \t]+", " ", line).strip()
        if not line:
            continue
        if paragraphs and not NEW_PARAGRAPH.match(line):
            paragraphs[-1] += " " + line
        else:
            paragraphs.append(line)
    text = "\n".join(paragraphs)

    # Drop everything up to and including the "138. Title.—" heading, which is
    # stored separately. A chapter heading sometimes precedes it.
    heading = re.search(rf"(?:^|\s)\[?{re.escape(number)}\.\s*(?=[\[A-Z])", text[:600])
    if heading:
        body = text[heading.end():]
        dash = re.search(r"[.\]]?\s?[—–]", body[: len(title) + 80])
        if dash:
            text = body[dash.end():].strip()
        elif body.lower().startswith(title.lower()[:40]):
            text = body[len(title):].lstrip(" .]") or body
        else:
            text = body
    return re.sub(r"\bdate ?1 as\b", "date as", text).strip(" \n–—")


def is_repealed(section):
    body = re.sub(r"[^a-z ]", "", section["text"].lower()).strip()
    return len(body) < 160 and bool(re.search(r"\b(repealed|omitted)\b", body + " " + section["title"].lower()))


def build_act(code, meta, rows):
    sections = []
    for row in rows:
        number = str(row["section_number"]).strip()
        title = re.sub(r"\s+", " ", row["section_title"] or "").strip(" .")
        raw = row["text"] or ""
        # A schedule printed after the last section is swallowed into it by the parser.
        if len(raw) > MAX_SECTION_CHARS:
            cut = re.search(r"\n\s*(THE\s+)?(FIRST\s+)?SCHEDULE", raw)
            raw = raw[: cut.start()] if cut else raw[:MAX_SECTION_CHARS]
        section = {
            "n": number,
            "title": title,
            "chapter": re.sub(r"\s+", " ", row["chapter_title"] or "").strip(),
            "text": clean_text(raw, number, title),
        }
        if is_repealed(section):
            section["repealed"] = True
        elif len(raw) < len(title) + 45 and len(section["text"]) < len(title) + 5:
            # Upstream captured the heading but lost the body. Say so rather than
            # let a bare heading pass for the law.
            section["missing"] = True
            section["text"] = ""
        sections.append(section)
    return {"code": code, **meta, "sections": sections}


def dump_act(act):
    """JSON with one section per line, to keep diffs readable."""
    head = {k: v for k, v in act.items() if k != "sections"}
    lines = ",\n".join("  " + json.dumps(s, ensure_ascii=False) for s in act["sections"])
    return json.dumps(head, ensure_ascii=False, indent=1)[:-2] + ',\n "sections": [\n' + lines + "\n ]\n}\n"


# ---------------------------------------------------------------------------
# Old to new criminal codes
# ---------------------------------------------------------------------------
# The official tables call these deleted. Saying only that would mislead, because
# a new section covers part of the same ground.
MAPPING_NOTES = {
    ("IPC", "124A"): "Sedition was not carried over. BNS section 152 separately punishes acts endangering the sovereignty, unity and integrity of India.",
    ("IPC", "377"): "Not carried over. The Supreme Court had already read it down for consensual acts between adults in Navtej Singh Johar (2018).",
    ("IPC", "497"): "Not carried over. The Supreme Court struck adultery down as an offence in Joseph Shine (2018).",
    ("IPC", "309"): "Not carried over as a general offence. BNS section 226 covers attempting suicide to compel or restrain a public servant.",
}


def build_mapping(raw):
    out = {}
    for name, (old, new) in MAPPINGS.items():
        table = {}
        for row in raw[name]:
            source = (row.get("source") or {}).get("section")
            if not source:
                continue
            entry = table.setdefault(source, {"title": "", "to": []})
            is_whole = row["lookup_key"] == source
            if is_whole or not entry["title"]:
                entry["title"] = (row["source"].get("title") or "").strip(" .")
            target = row.get("target")
            if target and target.get("section"):
                item = {"n": target.get("sub_section") or target["section"], "s": target["section"], "title": (target.get("title") or "").strip(" .")}
                if item not in entry["to"]:
                    entry["to"].insert(0, item) if is_whole else entry["to"].append(item)
            note = MAPPING_NOTES.get((old, source))
            if note:
                entry["note"] = note
        out[old] = {"new": new, "sections": table}
    return out


def build_offences(text):
    """First Schedule of the BNSS: is the offence cognizable, bailable, and who tries it."""
    keep = ("offence", "punishment", "cognizable", "bailable", "triable_by")
    out = {}
    for row in csv.DictReader(io.StringIO(text)):
        if row["status"] == "in force":
            out.setdefault(row["provision"], []).append({k: row[k].strip(" .") for k in keep})
    return out


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
def compare(old, new):
    """Return (problems that must stop the refresh, human-readable changes)."""
    problems, changes = [], []
    before = {s["n"]: s for s in old["sections"]}
    after = {s["n"]: s for s in new["sections"]}
    removed = [n for n in before if n not in after]
    added = [n for n in after if n not in before]
    if len(removed) > max(2, len(before) * MAX_SECTION_LOSS):
        problems.append(f"{new['code']}: {len(removed)} of {len(before)} sections disappeared")
    if removed:
        changes.append(f"{new['name']}: removed {', '.join(removed)}")
    if added:
        changes.append(f"{new['name']}: added {', '.join(added)}")
    for number in before.keys() & after.keys():
        a, b = before[number], after[number]
        if a["text"] == b["text"]:
            continue
        changes.append(f"{new['name']}, section {number} ({b['title']}): text changed")
        if len(b["text"]) < len(a["text"]) * (1 - MAX_TEXT_LOSS) and not b.get("repealed"):
            problems.append(f"{new['code']} s.{number}: text shrank from {len(a['text'])} to {len(b['text'])} characters")
    return problems, changes


def fetch(url):
    response = requests.get(url, timeout=300)
    response.raise_for_status()
    return response


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true", help="report changes without writing")
    parser.add_argument("--force", action="store_true", help="write even if validation finds problems")
    parser.add_argument("--sections", help="use a downloaded sections.json instead of fetching it")
    args = parser.parse_args()

    catalogue = load_catalogue()
    raw = Path(args.sections).read_bytes() if args.sections else fetch(SECTIONS_URL).content
    rows = json.loads(raw)
    by_act = {}
    for row in rows:
        by_act.setdefault(row["act_code"], []).append(row)

    problems, changes, acts = [], [], []
    for code, meta in catalogue.items():
        if code not in by_act:
            problems.append(f"{code}: missing upstream")
            continue
        act = build_act(code, meta, by_act[code])
        acts.append(act)
        path = ACTS_DIR / f"{code}.json"
        if path.exists():
            p, c = compare(json.loads(path.read_text(encoding="utf-8")), act)
            problems += p
            changes += c
        else:
            changes.append(f"{act['name']}: new, {len(act['sections'])} sections")

    print(f"{len(acts)} Acts, {sum(len(a['sections']) for a in acts)} sections, {len(changes)} changes")
    for line in changes[:200]:
        print(" -", line)
    if problems:
        print("\nProblems:")
        for line in problems:
            print(" !", line)
        if not args.force:
            return 1
    if args.check:
        return 0

    mapping = build_mapping({name: fetch(MAPPING_URL.format(name=name)).json() for name in MAPPINGS})
    offences = build_offences(fetch(OFFENCES_URL).text)

    ACTS_DIR.mkdir(exist_ok=True)
    for act in acts:
        (ACTS_DIR / f"{act['code']}.json").write_text(dump_act(act), encoding="utf-8")
    (HERE / "old_new.json").write_text(json.dumps(mapping, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (HERE / "offences.json").write_text(json.dumps(offences, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    upstream = hashlib.sha256(raw).hexdigest()
    old = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))
    if changes or old.get("upstream") != upstream:
        # The fingerprint lets a running server tell that it already has this text.
        refreshed = date.today().isoformat() if changes else old["refreshed"]
        manifest = {"refreshed": refreshed, "acts": len(acts), "sections": sum(len(a["sections"]) for a in acts), "upstream": upstream}
        (HERE / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    export.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
