"""Keeps the law current while the server runs, with no deploy and nobody watching.

Once a day a background thread does three things:

1. Statute text. The upstream dataset publishes a small file with the fingerprint
   of its current version. If that has changed, a separate process downloads the
   text, checks it, and builds a new search index, which the server then switches
   to. Checks are per Act: one that looks damaged keeps its old text, and the rest
   go ahead.

2. News. news.py looks for recent changes that are not in the statute text yet.

3. Vectors. If PINECONE_API is set, the Pinecone index is filled the first time and
   kept in step after that. Until it is complete, search uses keywords alone.

Everything is written to DATA_DIR. GET /health shows what happened last. Set
UPDATE_HOURS=0 to turn all of this off.

    python updater.py          # run one check now
"""
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from datetime import date, datetime, timezone
from pathlib import Path

import dotenv

dotenv.load_dotenv(Path(__file__).resolve().parent.parent / ".env")

import requests  # noqa: E402

import retrieval  # noqa: E402
from corpus import refresh  # noqa: E402
from retrieval import DATA_DIR  # noqa: E402

logger = logging.getLogger(__name__)

POINTER_URL = f"https://raw.githubusercontent.com/{refresh.KB}/sections.json"
UPDATE_HOURS = float(os.getenv("UPDATE_HOURS", "24"))
RETRY_SECONDS = 60 * 60
WORK_TIMEOUT_SECONDS = 50 * 60  # The first Pinecone upload takes about 20 minutes on its free plan.
LOCK_BEAT_SECONDS = 30
LOCK_STALE_SECONDS = 150  # Several missed beats: whoever held it was stopped, by a deploy for example.
BUSY = 3
MAX_BYTES = 150 * 1024 * 1024

# An Act rarely changes this much at once. A broken parse often does.
MAX_REWRITTEN = 0.4
MIN_REWRITTEN = 12
# Statute text never contains these, and the text ends up in front of a model.
SUSPICIOUS = re.compile(r"https?://|<\s*(?:script|iframe|img)|ignore (?:all |any )?(?:previous|prior|above)|system prompt|you are (?:now )?(?:an? )?(?:ai|assistant)", re.I)

# In the upstream dataset, but left out on purpose. See corpus/NOTICE.md.
SKIPPED = set(
    """ANRF_2023 BBEA_2026 BVA_2024 BILLS_LADING_2025 BOILERS_2025 COGSA_2025 CAPF_GA_2026 CEC_EC_2023 COASTAL_SHIP_2025 CAQM_2021 DAM_SAFETY_2021
    DELIMITATION_2026 FARM_REPEAL_2021 HSNSC_CESS_2025 ANTARCTIC_2022 PORTS_2025 INLAND_VESSELS_2021 ISO_2023 KERALA_NAME_2026 MPA_2021 MAN_2021
    MAP_2022 MSA_2025 WAKF_REPEAL_2025 NADA_2022 NABFID_2021 NCAHP_2021 NDC_2023 NIFTEM_2021 NNMC_2023 NSG_2025 PRP_2023 AIRCRAFT_OBJ_2025
    PCT_2023 GOA_ST_2025 RAA_2023 RAA_2025 TRIBHUVAN_UNI_2025 TRIB_REFORMS_2026""".split()
)


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write(name, payload):
    """Replace a file in one step, so a reader never sees half of it."""
    path = DATA_DIR / name
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(f".{os.getpid()}.tmp")
    partial.write_text(payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    partial.replace(path)


def read_status():
    status = retrieval._read_data("status.json", {})
    return status if isinstance(status, dict) else {}


def save_status(**changes):
    _write("status.json", {**read_status(), **changes})


# ---------------------------------------------------------------------------
# Statute text
# ---------------------------------------------------------------------------
def latest_fingerprint():
    """The sha256 of the current upstream text, from its Git LFS pointer file."""
    response = requests.get(POINTER_URL, timeout=30)
    response.raise_for_status()
    match = re.search(r"^oid sha256:([0-9a-f]{64})$", response.text[:1000], re.M)
    if not match:
        raise ValueError("The upstream fingerprint file is not in the expected form")
    return match.group(1)


def download(expected):
    digest, chunks, size = hashlib.sha256(), [], 0
    with requests.get(refresh.SECTIONS_URL, timeout=120, stream=True) as response:
        response.raise_for_status()
        for chunk in response.iter_content(1 << 20):
            size += len(chunk)
            if size > MAX_BYTES:
                raise ValueError("The upstream file is far larger than expected")
            digest.update(chunk)
            chunks.append(chunk)
    if digest.hexdigest() != expected:
        raise ValueError("The download does not match its fingerprint")
    return json.loads(b"".join(chunks))


def _words(text):
    return re.sub(r"[\W_]+", "", text.lower())


def review(old, new):
    """Return (problems, numbers of sections whose wording changed)."""
    problems, _ = refresh.compare(old, new)
    before = {s["n"]: s for s in old["sections"]}
    # Spacing and punctuation fixes are not changes in the law.
    changed = [s["n"] for s in new["sections"] if s["n"] not in before or _words(before[s["n"]]["text"]) != _words(s["text"])]
    if len(changed) > max(MIN_REWRITTEN, len(new["sections"]) * MAX_REWRITTEN):
        problems.append(f"{new['code']}: {len(changed)} of {len(new['sections'])} sections reworded at once")
    lost = [s["n"] for s in new["sections"] if s.get("missing") and s["n"] in before and not before[s["n"]].get("missing")]
    if lost:
        problems.append(f"{new['code']}: text lost in {', '.join(lost[:5])}")
    for section in new["sections"]:
        if section["n"] in changed and SUSPICIOUS.search(f"{section['title']} {section['text']}"):
            problems.append(f"{new['code']} s.{section['n']}: contains text that does not belong in a statute")
    return problems, changed


def describe_new_act(code, rows):
    """Catalogue entry for an Act upstream has added, named from its own section 1.
    None if it is not an Act people would look things up in."""
    if not re.fullmatch(r"[A-Z0-9_]{2,40}", code):
        return None
    first = " ".join(" ".join((r["text"] or "").split()) for r in rows[:2])
    match = re.search(r"may be called (?:the )?([A-Z][^.;—]{5,140}?,? ((?:19|20)\d\d))\b", first)
    if not match:
        return None
    name = match.group(1).strip()
    # These change other Acts, whose own text is updated instead.
    if re.search(r"amendment|repeal|appropriation|finance act|validation", name, re.I) or SUSPICIOUS.search(name):
        return None
    return {
        "name": name, "short": re.sub(r",?\s*\d{4}$", "", name), "year": int(match.group(2)),
        "domain": "Added recently", "status": "check commencement",
    }


def clear_overlay():
    """Drop text left over from before a deploy that shipped a different version."""
    for path in (DATA_DIR / "acts").glob("*.json"):
        path.unlink(missing_ok=True)


def apply_text(rows, fingerprint):
    """Check every Act and store the ones that pass. Returns the new status."""
    today = date.today().isoformat()
    by_act = {}
    for row in rows:
        by_act.setdefault(row["act_code"], []).append(row)

    status = read_status()
    fresh = status.get("base") != retrieval.BASE
    added = {} if fresh else retrieval._read_data("catalogue.json", {})
    changed_on = {} if fresh else dict(status.get("sections") or {})
    # retrieval.load() has already decided whether earlier overlay text still counts.
    catalogue = dict(retrieval.CATALOGUE)
    for code in by_act.keys() - catalogue.keys() - SKIPPED:
        meta = describe_new_act(code, by_act[code])
        if meta:
            catalogue[code] = added[code] = meta

    held, log, accepted, total, rejected = [], [], {}, 0, 0
    for code, meta in catalogue.items():
        path = retrieval.act_path(code)
        old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        if code not in by_act:
            held.append(f"{code}: missing upstream")
            total += len(old["sections"]) if old else 0
            continue
        new = refresh.build_act(code, meta, by_act[code])
        if old is None:
            problems = [f"{code} s.{s['n']}: contains text that does not belong in a statute" for s in new["sections"] if SUSPICIOUS.search(s["text"])]
            if problems:
                added.pop(code)
                rejected += 1
                held += problems[:3]
                continue
            log.append(f"Added {meta['name']}")
            changed = []
        else:
            problems, changed = review(old, new)
            if problems:
                held += problems[:3]
                total += len(old["sections"])
                continue
        total += len(new["sections"])
        if old is None or old["sections"] != new["sections"]:
            accepted[code] = refresh.dump_act(new)
        for number in changed:
            changed_on[f"{code}:{number}"] = today
        if changed:
            log.append(f"{meta['name']}: {len(changed)} sections changed ({', '.join(changed[:12])}{'…' if len(changed) > 12 else ''})")

    if fresh:
        clear_overlay()
    for code, text in accepted.items():
        _write(f"acts/{code}.json", text)
    _write("catalogue.json", added)
    manifest = {"refreshed": today if accepted else retrieval.MANIFEST["refreshed"], "acts": len(catalogue) - rejected, "sections": total}
    save_status(
        base=retrieval.BASE, upstream=fingerprint, manifest=manifest, sections=changed_on, held=held[:50],
        log=[{"date": today, "what": line} for line in log[:100]] + (status.get("log") or [])[:200],
    )
    return accepted


def check_text():
    """Update the statute text if there is a newer version. Returns True if it changed."""
    fingerprint = latest_fingerprint()
    status = read_status()
    if status.get("base") == retrieval.BASE and status.get("upstream") == fingerprint:
        save_status(checked=_now())
        return False
    if status.get("base") != retrieval.BASE and retrieval.MANIFEST.get("upstream") == fingerprint:
        # The code was deployed with this version already in it.
        clear_overlay()
        _write("catalogue.json", {})
        save_status(base=retrieval.BASE, upstream=fingerprint, manifest=None, sections={}, held=[], checked=_now())
        return False
    accepted = apply_text(download(fingerprint), fingerprint)
    save_status(checked=_now())
    retrieval.load()
    retrieval.library.reload()
    return bool(accepted)


def check_vectors():
    """Bring Pinecone in step with the text. None if it is not set up."""
    if not retrieval.vectors.configured:
        return None
    save_status(vectors_tried=_now())
    current = retrieval._fingerprint()
    if read_status().get("vectors") == current:
        return False
    retrieval.vectors.sync(retrieval.library)
    save_status(vectors=current)
    return True


# ---------------------------------------------------------------------------
# Running it
# ---------------------------------------------------------------------------
class _Lock:
    """Stops two server processes doing the same work."""

    def __init__(self):
        self.path = DATA_DIR / "update.lock"
        self.done = threading.Event()

    def __enter__(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        try:
            if time.time() - self.path.stat().st_mtime > LOCK_STALE_SECONDS:
                self.path.unlink(missing_ok=True)
        except OSError:
            pass
        try:
            os.close(os.open(self.path, os.O_CREAT | os.O_EXCL))
            self.held = True
            threading.Thread(target=self._beat, daemon=True).start()
        except FileExistsError:
            self.held = False
        return self.held

    def _beat(self):
        while not self.done.wait(LOCK_BEAT_SECONDS):
            try:
                os.utime(self.path)
            except OSError:
                return

    def __exit__(self, *_):
        self.done.set()
        if self.held:
            self.path.unlink(missing_ok=True)


def run_once():
    """One full check, in this process. Returns 0, 1 if a part of it failed, or BUSY."""
    import news

    with _Lock() as mine:
        if not mine:
            print("Another update is running.")
            return BUSY
        failed = {}
        for name, step in (("text", check_text), ("news", news.check), ("vectors", check_vectors)):
            try:
                print(f"{name}: { {True: 'updated', False: 'nothing new', None: 'skipped, its API key is not set'}[step()] }", flush=True)
            except Exception as exc:
                logger.error("The %s check failed: %s: %s", name, type(exc).__name__, exc)
                failed[name] = f"{type(exc).__name__}: {str(exc)[:200]}"
        save_status(errors=failed, ran=_now())
    return 1 if failed else 0


def _has_unfinished_work(status):
    """A key added since the last run, or an upload that a restart cut short, should
    not have to wait a day. One that failed does: its quota may be used up."""
    if not status.get("ran"):
        return False
    upload = retrieval.vectors.configured and not status.get("vectors") and "vectors" not in (status.get("errors") or {})
    return upload or (bool(os.getenv("GROQ_API")) and not status.get("news_tried"))


def _seconds_until_due():
    status = read_status()
    if _has_unfinished_work(status):
        return 0
    try:
        age = time.time() - datetime.fromisoformat(status["ran"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return 0
    # A failed text check is worth repeating soon. A failed news search is not: it
    # uses the same Groq allowance as people's questions.
    if "text" in (status.get("errors") or {}):
        return max(0, RETRY_SECONDS - age)
    if status.get("base") != retrieval.BASE:
        return 0
    return max(0, UPDATE_HOURS * 3600 - age)


def _loop(start_after):
    time.sleep(start_after)
    seen, attempted = None, 0
    while True:
        try:
            # The second test holds even if the status file cannot be written.
            if _seconds_until_due() == 0 and time.time() - attempted > RETRY_SECONDS:
                before, attempted = attempted, time.time()
                # A separate process, because parsing the text needs memory the
                # server should not keep, and must not slow down answers.
                result = subprocess.run([sys.executable, str(Path(__file__).resolve())], timeout=WORK_TIMEOUT_SECONDS, check=False)
                if result.returncode == BUSY:
                    attempted = before  # Look again in a few minutes.
            status = read_status()
            version = (status.get("upstream"), status.get("news_checked"), status.get("checked"), status.get("vectors"))
            if version != seen:
                seen = version
                retrieval.load()
                retrieval.library.reload()
        except Exception as exc:
            logger.error("Update check failed: %s: %s", type(exc).__name__, exc)
        time.sleep(max(300, min(_seconds_until_due(), 3600)))


def start(start_after=20):
    """Begin checking in the background. Does nothing if updates are turned off."""
    if UPDATE_HOURS <= 0:
        return None
    thread = threading.Thread(target=_loop, args=(start_after,), name="updater", daemon=True)
    thread.start()
    return thread


def summary():
    """What to show on /health."""
    status = read_status()
    return {
        "enabled": UPDATE_HOURS > 0,
        "lastRun": status.get("ran"),
        "errors": status.get("errors") or {},
        "held": status.get("held") or [],
        "recent": (status.get("log") or [])[:10],
        "vectorsReady": retrieval.vectors.configured and bool(status.get("vectors")),
        "newsLastSearched": status.get("news_checked"),
        "newsLastResult": status.get("news_result"),
        "newsFound": len(retrieval._read_data("news.json", [])),
    }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    sys.exit(run_once())
