"""Search over the statute corpus.

Four signals are combined, because each fails where another works:

  exact    "section 138 NI Act", "498A", "Article 21" name a section outright.
           References to a repealed code also bring in the section that replaced it.
  topics   Everyday problems ("cheque bounced") map to the sections that govern
           them, whose own wording ("dishonour... insufficiency of funds") often
           shares no word with the question.
  keyword  BM25 over section titles and text (SQLite FTS5, no external service).
  vector   Optional. Pinecone's hosted multilingual embeddings, used when
           PINECONE_API is set and `python retrieval.py embed` has been run.

The keyword index is built from corpus/ on first use and rebuilt when it changes.
updater.py keeps newer text in DATA_DIR while the server runs; load() lays it over
the text that shipped with the code.
"""
import hashlib
import json
import logging
import os
import re
import sqlite3
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import date
from pathlib import Path

logger = logging.getLogger(__name__)

CORPUS_DIR = Path(__file__).resolve().parent / "corpus"
INDEX_DIR = Path(os.getenv("INDEX_DIR") or Path(__file__).resolve().parent / ".index")
INDEX_VERSION = 5
# Where updater.py keeps what it finds. Give this a persistent disk in production;
# without one it is simply found again after each deploy.
DATA_DIR = Path(os.getenv("DATA_DIR") or Path(__file__).resolve().parent / ".data")
try:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not os.access(DATA_DIR, os.W_OK):
        raise PermissionError(DATA_DIR)
except OSError:
    logger.warning("Cannot write to %s, so updates will not survive a restart", DATA_DIR)
    DATA_DIR = Path(tempfile.gettempdir()) / "lawpal-data"

CHUNK_CHARS = 1500
MAX_PASSAGE_CHARS = 1900
RRF_K = 20
REPEALED_WEIGHT = 0.3
DEFINITIONS_WEIGHT = 0.6
MODE_WEIGHT = 1.35
VECTOR_WEIGHT = 1.3
# Acts written for a trade or a regulator. They use everyday words ("notice",
# "payment", "child") in passing and would otherwise crowd out the general law.
SPECIALIST_WEIGHT = 0.65
SPECIALIST_ACTS = set(
    """ADVOCATES ARMS ATA BRA CHIT COMPETITION COMMERCIAL_COURTS CONTEMPT_COURTS CUSTOMS DCA DESIGNS EA FCRA FEMA GI IGST INSURANCE IRDAI
    MEDIATION_2023 PBPTA PCRA PHRA PMLA PSSA RBI RDBA RPA SCRA SEBI TELECOM UAPA VSA WPA CRPI_2022 POST_OFFICE_2023 ART_2021 SURROGACY_2021
    CAQM_2021 AADHAAR ITA CGST CA IBC LLP""".split()
)
VECTOR_TIMEOUT_SECONDS = 6

EMBED_MODEL = "multilingual-e5-large"
EMBED_DIMENSION = 1024
EMBED_BATCH = 96
EMBED_WAIT_SECONDS = 30


def _read(name):
    return json.loads((CORPUS_DIR / name).read_text(encoding="utf-8"))


def _read_data(name, default):
    """A file updater.py wrote, or the default if it is absent or damaged."""
    try:
        return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _hash_files(paths):
    digest = hashlib.sha256()
    for path in paths:
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


# Identifies the text that shipped with the code. Newer text laid over it is
# dropped when a deploy ships different text, so an old overlay cannot win.
BASE = _hash_files(sorted((CORPUS_DIR / "acts").glob("*.json")))

OLD_NEW = _read("old_new.json")
OFFENCES = _read("offences.json")
# How people describe the problem a section deals with. Search-only: it is never
# shown to readers or to the model, because it is not the law.
PLAIN = _read("plain.json")
_topics = _read("topics.json")
TOPICS = {t["id"]: t for t in _topics["topics"]}
HELP = _topics["help"]
MODES = {m["id"]: m for m in _read("modes.json")}

# Filled in by load(). Changed in place, so other modules may hold on to them.
CATALOGUE = {}
UPDATES = []
MANIFEST = {}
AUTO_CHANGED = {}


def act_path(code):
    """The newest accepted text of an Act."""
    newer = DATA_DIR / "acts" / f"{code}.json"
    return newer if _overlay and newer.exists() else CORPUS_DIR / "acts" / f"{code}.json"


def _replace(target, new):
    """Update a shared dict without ever leaving it empty for other threads."""
    target.update(new)
    for key in target.keys() - new.keys():
        del target[key]


def load():
    """Read the corpus, with anything updater.py has added laid over it."""
    global _overlay
    status = _read_data("status.json", {})
    _overlay = status.get("base") == BASE
    catalogue, manifest = _read("catalogue.json"), _read("manifest.json")
    if _overlay:
        catalogue.update(_read_data("catalogue.json", {}))
        manifest.update(status.get("manifest") or {})
    manifest["checked"] = status.get("checked")
    manifest["newsChecked"] = status.get("news_checked")
    _replace(CATALOGUE, catalogue)
    _replace(MANIFEST, manifest)
    reviewed = _read("updates.json")
    links = {u["source"]["url"] for u in reviewed}
    UPDATES[:] = reviewed + [u for u in _read_data("news.json", []) if u["source"]["url"] not in links]
    _replace(AUTO_CHANGED, status.get("sections") or {} if _overlay else {})
    if "vectors" in globals():
        vectors.ready = bool(status.get("vectors"))
    _compile_references()


# ---------------------------------------------------------------------------
# References such as "section 138 of the NI Act"
# ---------------------------------------------------------------------------
_EXTRA_ALIASES = {
    "BNS": ["nyaya sanhita", "bharatiya nyaya sanhita", "भारतीय न्याय संहिता"],
    "BNSS": ["nagarik suraksha sanhita", "bharatiya nagarik suraksha sanhita"],
    "BSA": ["sakshya adhiniyam", "bharatiya sakshya adhiniyam"],
    "IPC": ["indian penal code", "penal code", "आईपीसी", "भादंवि"],
    "CRPC": ["cr.p.c.", "cr.p.c", "criminal procedure code", "code of criminal procedure", "सीआरपीसी"],
    "IEA": ["indian evidence act", "evidence act"],
    "NIA": ["negotiable instruments act", "ni act", "n.i. act"],
    "IT_ACT": ["information technology act", "it act", "i.t. act"],
    "COI": ["constitution", "constitution of india", "संविधान"],
    "HMA": ["hindu marriage act", "hma"],
    "DV": ["domestic violence act", "dv act", "pwdva"],
    "CPA": ["consumer protection act", "consumer act"],
    "MVA": ["motor vehicles act", "motor vehicle act", "mv act"],
    "TPA": ["transfer of property act", "tp act", "tpa"],
    "ICA": ["indian contract act", "contract act"],
    "ITA": ["income tax act", "income-tax act"],
    "RTI": ["rti act", "right to information act"],
    "SCST": ["sc/st act", "sc st act", "atrocities act", "scst act"],
    "DPDPA": ["dpdp act", "dpdpa", "data protection act"],
    "MWPSC": ["senior citizens act", "senior citizen act"],
    "ACA": ["arbitration act", "arbitration and conciliation act"],
    "CA": ["companies act"],
    "COW": ["code on wages", "wage code"],
    "CSS": ["social security code", "code on social security"],
    "IRC": ["industrial relations code", "ir code"],
    "OSH": ["osh code"],
}
# Codes that are also ordinary words or common abbreviations for something else.
_AMBIGUOUS_CODES = {"AIR", "WATER", "CA", "ICA", "LA", "EA", "GI", "STAMP", "ARMS", "INSURANCE", "IPA", "CHIT", "MHA", "COI", "JJ", "DV"}


def _build_aliases():
    aliases = {}
    for code, meta in CATALOGUE.items():
        names = {meta["short"].lower(), re.sub(r",?\s*\d{4}$", "", meta["name"]).lower()}
        if code not in _AMBIGUOUS_CODES and "_" not in code:
            names.add(code.lower())
        names.update(_EXTRA_ALIASES.get(code, []))
        for name in names:
            # An Act added later never takes over a name already in use.
            aliases.setdefault(name, code)
    return aliases


_NUMBER = r"(\d{1,3}[a-z]{0,2})(?![\w%])((?:\s?\([0-9a-z]{1,4}\))*)"
_WORD = r"(?:sections?|secs?\.?|s\.|u/s\.?|articles?|art\.?|धारा|कलम|अनुच्छेद)"
_LETTERED = re.compile(r"(?<![\w.])(\d{2,3}[a-z])(?!\w)", re.I)
# "is 377 still a crime", "a 420 case"
_BARE_CRIME = re.compile(r"(?<![\w.,])(\d{3}[a-z]?)(?![\w.,%])(?=.*\b(?:crime|case|fir|offence|charge|charged|accused|illegal|ipc)\b)|"
                         r"\b(?:crime|case|fir|offence|charged?|booked)\b.{0,12}(?<![\w.,])(\d{3}[a-z]?)(?![\w.,%])", re.I)


def _compile_references():
    """Build the patterns that spot Act names. Run again when an Act is added."""
    global ALIASES, _REF_THEN_ACT, _BARE_THEN_ACT, _ACT_THEN_REF, _NAMED_ACT
    ALIASES = _build_aliases()
    names = "|".join(re.escape(a) for a in sorted(ALIASES, key=len, reverse=True))
    _REF_THEN_ACT = re.compile(
        rf"{_WORD}\s*{_NUMBER}(?:\s*(?:,|of|in|under|from)?\s*(?:the\s+)?(?:indian\s+)?({names})(?!\w))?", re.I
    )
    _BARE_THEN_ACT = re.compile(rf"(?<![\w.]){_NUMBER}\s*(?:,|of)?\s*(?:the\s+)?({names})(?!\w)", re.I)
    _ACT_THEN_REF = re.compile(rf"(?<!\w)({names})(?:\s*,?\s*{_WORD})?\s*{_NUMBER}", re.I)
    _NAMED_ACT = re.compile(rf"(?<!\w)({names})(?!\w)", re.I)


load()

# Sections people cite by number alone.
_FAMOUS = {
    "IPC": "34 120B 124A 144 147 148 149 153A 188 294 295A 302 304 304A 304B 306 307 323 324 325 326 326A 341 354 354A 354B 354C 354D 363 366 376 377 379 380 384 392 395 406 409 411 415 420 427 447 448 452 465 467 468 471 494 497 498A 499 500 504 506 509 511",
    "CRPC": "41A 125 154 156 161 164 167 173 197 200 313 319 320 340 437 438 439 482",
    "NIA": "138 139 143A 148",
    "IEA": "65B 27 45",
    "IT_ACT": "66A 66C 66D 66E 67 67A 67B 69A",
    "HMA": "13B 9 24",
    "COI": "",
}
_FAMOUS_BY_NUMBER = {}
for _code, _numbers in _FAMOUS.items():
    for _n in _numbers.split():
        _FAMOUS_BY_NUMBER.setdefault(_n, _code)
# Section 144 without an Act almost always means prohibitory orders.
_FAMOUS_BY_NUMBER["144"] = "CRPC"


def _canonical(number):
    match = re.match(r"(\d+)([a-z]*)", number, re.I)
    return match.group(1).lstrip("0") + match.group(2).upper()


def parse_references(text, nearby=None):
    """Return [(act code, section number)] named in the text, in order. `nearby` maps
    a number to the Act it belongs to here, for sections named without one."""
    nearby = nearby or {}
    found, spans = [], []

    def add(act, number, span):
        if any(a < span[1] and span[0] < b for a, b in spans):
            return
        spans.append(span)
        if act and (act, number) not in found:
            found.append((act, number))

    for match in _REF_THEN_ACT.finditer(text):
        number, act = _canonical(match.group(1)), match.group(3)
        if act:
            add(ALIASES[act.lower()], number, match.span())
    for match in _BARE_THEN_ACT.finditer(text):
        add(ALIASES[match.group(3).lower()], _canonical(match.group(1)), match.span())
    for match in _ACT_THEN_REF.finditer(text):
        add(ALIASES[match.group(1).lower()], _canonical(match.group(2)), match.span())
    for match in _REF_THEN_ACT.finditer(text):
        number = _canonical(match.group(1))
        is_article = re.match(r"art|अनु", match.group(0), re.I)
        add("COI" if is_article else nearby.get(number) or _FAMOUS_BY_NUMBER.get(number), number, match.span())
    for match in _BARE_CRIME.finditer(text):
        number = _canonical(match.group(1) or match.group(2))
        is_money = re.search(r"(?:paid|rs\.?|₹|inr|only|for)\s*$", text[: match.start(1 if match.group(1) else 2)], re.I)
        if _FAMOUS_BY_NUMBER.get(number) == "IPC" and not is_money:
            add("IPC", number, match.span(1 if match.group(1) else 2))
    for match in _LETTERED.finditer(text):
        number = _canonical(match.group(1))
        if number in _FAMOUS_BY_NUMBER:
            add(_FAMOUS_BY_NUMBER[number], number, match.span())
    return found


def successors(act, number):
    """Sections of the 2023 codes that replaced a section of a repealed code."""
    table = OLD_NEW.get(act)
    entry = table and table["sections"].get(number)
    return [(table["new"], item["s"]) for item in entry["to"]] if entry else []


def convert(act, number):
    """Old-to-new lookup for the converter. None if the old code has no such section."""
    act = act.upper()
    number = _canonical(number) if re.match(r"\d", number or "") else ""
    table = OLD_NEW.get(act)
    entry = table and table["sections"].get(number)
    if not entry:
        return None
    return {
        "from": {"act": act, "short": CATALOGUE[act]["short"], "n": number, "title": entry["title"]},
        "to": [{"act": table["new"], "short": CATALOGUE[table["new"]]["short"], **item} for item in entry["to"]],
        "note": entry.get("note"),
        "offences": [o for item in entry["to"] for o in offences_for(table["new"], item["n"])][:6],
    }


def offences_for(act, number):
    """Cognizable, bailable and trial court, from the First Schedule of the BNSS."""
    if act != "BNS":
        return []
    if number in OFFENCES:
        return [{"provision": number, **o} for o in OFFENCES[number]]
    return [{"provision": p, **o} for p, items in OFFENCES.items() if p.split("(")[0] == number for o in items]


# ---------------------------------------------------------------------------
# Topics
# ---------------------------------------------------------------------------
def _signal_pattern(signal):
    """Match a signal phrase, allowing a few words inside it: "cheque bounced"
    should also find "the cheque he gave me bounced"."""
    words = [re.escape(w) for w in signal.split()]
    gap = r"\W+(?:\w+\W+){0,4}?" if len(words) == 2 else r"\W+"
    # Short signals take no -ed: "fir" must not match "fired".
    ending = "(?:s|ed|es)?" if len(signal) > 4 else "s?"
    return re.compile(rf"(?<!\w){gap.join(words)}{ending}(?!\w)", re.I)


_TOPIC_PATTERNS = [(t["id"], _signal_pattern(signal), 1 + signal.count(" ")) for t in TOPICS.values() for signal in t["signals"]]

# Our own suggestions come back word for word when someone clicks one.
_SUGGESTED = {q: t["id"] for t in TOPICS.values() for q in [t["starter"], *(f["q"] for f in t["follow_ups"])]}


def detect_topics(text, limit=2):
    """Topic ids the text is about, strongest first. Longer phrases count for more."""
    if text.strip() in _SUGGESTED:
        return [_SUGGESTED[text.strip()]]
    scores = {}
    for topic_id, pattern, weight in _TOPIC_PATTERNS:
        if pattern.search(text):
            scores[topic_id] = scores.get(topic_id, 0) + weight
    ranked = sorted(scores, key=lambda t: -scores[t])
    return [t for t in ranked if scores[t] >= scores[ranked[0]] * 0.5][:limit]


# ---------------------------------------------------------------------------
# Keyword index
# ---------------------------------------------------------------------------
STOPWORDS = set(
    """a about after against all also am an and any are as at be because been before being below between but by can cannot could did do does
    doing down during each for from further get gets getting give given go going got had has have having he her here hers him his how i if in into
    is it its just know law legal let like made make makes many may me might more most much must my need no nor not now of off on once one only or other our
    out over own please same section sections shall she should so some someone something somebody still such take tell than that the their them then
    there these they thing this those through to too under until up us very want was we went were what when where which while who whom why
    will with without would yes you your act india indian ok okay really happen happens happened long hi hey hello thanks thank please namaste""".split()
)
# What people say, and what the statute says.
EXPANSIONS = {
    "landlord": "lessor", "tenant": "lessee", "rent": "lease rent", "evict": "eviction determination lease", "deposit": "deposit",
    "salary": "wages", "boss": "employer", "fired": "retrenchment termination dismissal", "sacked": "retrenchment dismissal", "job": "employment",
    "stole": "theft", "stolen": "theft", "robbed": "robbery", "bribe": "gratification undue advantage public servant", "cheated": "cheating",
    "fake": "forgery false", "forged": "forgery", "beat": "hurt", "hit": "hurt", "killed": "death murder culpable homicide", "raped": "rape",
    "kidnapped": "kidnapping", "threat": "intimidation", "blackmail": "extortion", "stalker": "stalking", "cop": "police officer", "lawyer": "advocate legal practitioner",
    "alimony": "maintenance", "kids": "children custody", "kid": "child", "wife": "wife", "ex": "divorced", "will": "will testator", "gift": "gift donor",
    "refund": "refund compensation", "seller": "seller trader", "builder": "promoter", "flat": "apartment", "homebuyer": "allottee",
    "drugs": "narcotic", "drug": "narcotic", "gun": "firearm arms licence", "suicide": "suicide", "fir": "information cognizable offence",
    "bounced": "dishonour", "loan": "loan debt", "company": "company", "startup": "company", "visa": "foreigner visa", "passport": "passport",
    "video": "electronic record", "whatsapp": "electronic record", "email": "electronic record", "screenshot": "electronic record", "evidence": "evidence",
    "overtime": "overtime extra wages", "maternity": "maternity benefit", "pregnant": "maternity benefit", "noise": "nuisance", "pollution": "pollution",
    "accident": "accident", "snatched": "snatching", "chain": "", "disabled": "disability", "parents": "parents senior citizen",
}


def _terms(text):
    # Bare numbers are dropped: parse_references handles the ones that mean something.
    text = text.lower()
    if re.search(r"\b(a|the|my|his|her|their|registered|valid|last|unregistered) will\b(?! (be|not|get|have|go|come))", text):
        text += " testator wills"
    words = [w for w in re.findall(r"[^\W_]+", text) if len(w) > 1 and not w.isdigit() and w not in STOPWORDS]
    terms = []
    for word in words:
        for term in [word, *EXPANSIONS.get(word, "").split()]:
            if term not in terms:
                terms.append(term)
    return terms[:32]


def chunk_text(text):
    """Split at sub-section boundaries so each chunk still reads as law."""
    chunks, current = [], ""
    for paragraph in text.split("\n"):
        while len(paragraph) > CHUNK_CHARS * 1.5:
            cut = paragraph.rfind(". ", 0, CHUNK_CHARS)
            cut = cut + 1 if cut > CHUNK_CHARS // 3 else CHUNK_CHARS
            if current:
                chunks.append(current)
                current = ""
            chunks.append(paragraph[:cut].strip())
            paragraph = paragraph[cut:].strip()
        if current and len(current) + len(paragraph) > CHUNK_CHARS:
            chunks.append(current)
            current = ""
        current = f"{current}\n{paragraph}" if current else paragraph
    if current.strip():
        chunks.append(current)
    return chunks


def _fingerprint():
    files = _hash_files([CORPUS_DIR / "plain.json", *(act_path(code) for code in CATALOGUE)])
    return hashlib.sha256(f"v{INDEX_VERSION}:{CHUNK_CHARS}:{files}".encode()).hexdigest()[:16]


def build_index(path):
    db = sqlite3.connect(path)
    db.executescript(
        """
        CREATE TABLE sections (id INTEGER PRIMARY KEY, act TEXT, n TEXT, title TEXT, chapter TEXT, text TEXT, state TEXT);
        CREATE UNIQUE INDEX by_ref ON sections (act, n);
        CREATE TABLE chunks (id INTEGER PRIMARY KEY, section INTEGER, position INTEGER, text TEXT);
        CREATE INDEX by_section ON chunks (section);
        CREATE VIRTUAL TABLE fts USING fts5 (act, title, plain, body, content='', tokenize='porter unicode61');
        """
    )
    for code, meta in CATALOGUE.items():
        act = json.loads(act_path(code).read_text(encoding="utf-8"))
        for section in act["sections"]:
            state = "repealed" if section.get("repealed") else "missing" if section.get("missing") else ""
            row = db.execute(
                "INSERT INTO sections (act, n, title, chapter, text, state) VALUES (?, ?, ?, ?, ?, ?)",
                (code, section["n"], section["title"], section["chapter"], section["text"], state),
            )
            if state:
                continue
            plain = PLAIN.get(f"{code}:{section['n']}", "")
            for position, chunk in enumerate(chunk_text(section["text"])):
                inserted = db.execute("INSERT INTO chunks (section, position, text) VALUES (?, ?, ?)", (row.lastrowid, position, chunk))
                db.execute("INSERT INTO fts (rowid, act, title, plain, body) VALUES (?, ?, ?, ?, ?)", (inserted.lastrowid, meta["name"], section["title"], plain, chunk))
    db.execute("INSERT INTO fts (fts) VALUES ('optimize')")
    db.commit()
    db.close()


class Library:
    """Read access to the corpus. Safe to share between threads."""

    def __init__(self, directory=INDEX_DIR):
        self._directory = Path(directory)
        self._local = threading.local()
        self._lock = threading.Lock()
        self._path = None

    def reload(self):
        """Switch to the current corpus. Threads already reading keep the old index
        until their next request."""
        path = self._ensure(rebuild=True)
        self.use_latest()
        return path

    def use_latest(self):
        """Call at the start of a request: section ids differ between indexes, so
        one request must not mix two of them."""
        if getattr(self._local, "path", None) not in (None, self._path):
            self._local.db.close()
            self._local.db = self._local.path = None

    def _ensure(self, rebuild=False):
        with self._lock:
            if self._path and not rebuild:
                return self._path
            name = f"corpus-{_fingerprint()}.sqlite3"
            directory = self._directory
            try:
                directory.mkdir(parents=True, exist_ok=True)
                writable = os.access(directory, os.W_OK)
            except OSError:
                writable = False
            if not (directory / name).exists() and not writable:
                directory = Path(tempfile.gettempdir()) / "lawpal-index"
                directory.mkdir(parents=True, exist_ok=True)
            path = directory / name
            if not path.exists():
                logger.info("Building the search index")
                # Built aside and renamed, so a second process never reads half an index.
                partial = directory / f"{name}.{os.getpid()}.tmp"
                partial.unlink(missing_ok=True)
                build_index(partial)
                partial.replace(path)
                # The previous index stays: a running server reads it until it switches.
                indexes = sorted(directory.glob("corpus-*.sqlite3"), key=lambda p: p.stat().st_mtime, reverse=True)
                for stale in indexes[2:]:
                    try:
                        stale.unlink(missing_ok=True)
                    except OSError:
                        pass  # Windows will not delete a file that is still open.
            self._path = path
            return path

    @property
    def db(self):
        if getattr(self._local, "db", None) is None:
            path = self._ensure()
            self._local.db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            self._local.db.row_factory = sqlite3.Row
            self._local.path = path
        return self._local.db

    def section(self, act, number):
        return self.db.execute("SELECT * FROM sections WHERE act = ? AND n = ?", (act, number)).fetchone()

    def section_by_id(self, section_id):
        return self.db.execute("SELECT * FROM sections WHERE id = ?", (section_id,)).fetchone()

    def neighbours(self, section_id, act):
        def one(op, order):
            return self.db.execute(
                f"SELECT n, title FROM sections WHERE act = ? AND id {op} ? ORDER BY id {order} LIMIT 1", (act, section_id)
            ).fetchone()

        return one("<", "DESC"), one(">", "ASC")

    def contents(self, act):
        return self.db.execute("SELECT n, title, chapter, state FROM sections WHERE act = ? ORDER BY id", (act,)).fetchall()

    def keyword(self, text, limit=30, only_sections=None, act=None, headings_only=False):
        """BM25 matches as [(section id, chunk id, score)], best first, one per section."""
        terms = _terms(text)
        if not terms:
            return []
        match = " OR ".join(f'"{t}"' for t in terms)
        if headings_only:
            match = f"{{title plain}} : ({match})"
        where, params = "", [match]
        if only_sections is not None:
            if not only_sections:
                return []
            where = f" AND c.section IN ({','.join('?' * len(only_sections))})"
            params += list(only_sections)
        if act:
            where += " AND s.act = ?"
            params.append(act)
        rows = self.db.execute(
            f"""SELECT c.section AS section, c.id AS chunk, bm25(fts, 1.0, 5.0, 6.0, 1.0) AS score
                FROM fts JOIN chunks c ON c.id = fts.rowid JOIN sections s ON s.id = c.section
                WHERE fts MATCH ?{where} ORDER BY score LIMIT ?""",
            (*params, limit * 3),
        ).fetchall()
        best = {}
        for row in rows:
            best.setdefault(row["section"], (row["section"], row["chunk"], -row["score"]))
        return list(best.values())[:limit]

    def passage(self, section, query):
        """The part of a section to show the model: all of it, or the best-matching chunks in order."""
        if len(section["text"]) <= MAX_PASSAGE_CHARS:
            return section["text"], False
        chunks = self.db.execute("SELECT id, position, text FROM chunks WHERE section = ? ORDER BY position", (section["id"],)).fetchall()
        terms = _terms(query)

        def overlap(chunk):
            body = chunk["text"].lower()
            return sum(1 for t in terms if t[:6] in body)

        ranked = sorted(chunks, key=lambda c: (-overlap(c), c["position"]))
        chosen, size = [], 0
        for chunk in ranked:
            if chosen and size + len(chunk["text"]) > MAX_PASSAGE_CHARS:
                continue
            chosen.append(chunk)
            size += len(chunk["text"])
            if size > MAX_PASSAGE_CHARS * 0.75:
                break
        chosen.sort(key=lambda c: c["position"])
        return "\n[…]\n".join(c["text"] for c in chosen), len(chosen) < len(chunks)


# ---------------------------------------------------------------------------
# Vector search (optional)
# ---------------------------------------------------------------------------
class VectorIndex:
    """Pinecone, with embeddings computed by Pinecone, so the server needs no ML model."""

    def __init__(self, api_key=None, name=None):
        self.api_key = api_key if api_key is not None else os.getenv("PINECONE_API", "")
        # A new name on purpose: the old "lawpal" index holds 384-dimension
        # vectors from another model, which cannot be mixed with these.
        self.name = name or os.getenv("PINECONE_INDEX", "lawpal-acts")
        self.namespace = "acts"
        self.ready = True  # False while the first upload is under way: half an index misleads.
        self._client = self._index = None
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="vector")

    def read_env(self):
        """Take the key from .env when run from the command line, as app.py does."""
        import dotenv

        dotenv.load_dotenv(Path(__file__).resolve().parent.parent / ".env")
        self.api_key = os.getenv("PINECONE_API", "")
        self.name = os.getenv("PINECONE_INDEX") or self.name

    @property
    def configured(self):
        return bool(self.api_key)

    def _connect(self):
        with self._lock:
            if self._index is None:
                from pinecone import Pinecone

                self._client = Pinecone(api_key=self.api_key)
                self._index = self._client.Index(self.name)
            return self._client, self._index

    def _embed_patiently(self, texts):
        """Embed passages, waiting out the per-minute limit of the free plan."""
        for attempt in range(6):
            try:
                return self._embed(texts, "passage")
            except Exception as exc:
                if getattr(exc, "status", getattr(exc, "status_code", None)) != 429 or attempt == 5:
                    raise
                if getattr(exc, "reason", None) == "MONTHLY_LIMIT_EXCEEDED":
                    raise  # Tomorrow's check carries on from here once the quota resets.
                time.sleep(EMBED_WAIT_SECONDS)

    def _embed(self, texts, input_type):
        client, _ = self._connect()
        result = client.inference.embed(model=EMBED_MODEL, inputs=texts, parameters={"input_type": input_type, "truncate": "END"})
        return [list(item.values) for item in result]

    def _nearest(self, vector, limit):
        _, index = self._connect()
        response = index.query(namespace=self.namespace, vector=vector, top_k=limit, include_metadata=True)
        return list(dict.fromkeys((match.metadata["act"], match.metadata["n"]) for match in response.matches))

    def _query(self, texts, limit):
        embedded = self._embed(texts, "query")
        return [self._nearest(vector, limit) for vector in embedded]

    def query(self, texts, limit=20):
        """For each text, [(act, number)] nearest in meaning. Never raises: search
        works without it."""
        if not self.configured or not self.ready or not texts:
            return []
        future = self._pool.submit(self._query, list(texts), limit)
        try:
            # Enforced here because the client's own connection retries can block for minutes.
            return future.result(timeout=VECTOR_TIMEOUT_SECONDS)
        except FutureTimeout:
            logger.error("Vector search exceeded %ss; using keyword search only", VECTOR_TIMEOUT_SECONDS)
        except Exception as exc:
            logger.error("Vector search failed, using keyword search only: %s", type(exc).__name__)
        return []

    def sync(self, library):
        """Upload chunks that are new or changed and delete ones that are gone. If it
        stops halfway, the next run carries on from there."""
        from pinecone import Pinecone, ServerlessSpec

        if not self.configured:
            raise SystemExit("PINECONE_API is not set.")
        client = Pinecone(api_key=self.api_key)
        if not client.has_index(self.name):
            client.create_index(
                name=self.name, dimension=EMBED_DIMENSION, metric="cosine",
                spec=ServerlessSpec(cloud="aws", region=os.getenv("PINECONE_ENV", "us-east-1")),
            )
        _, index = self._connect()

        wanted = {}
        rows = library.db.execute(
            "SELECT s.act, s.n, s.title, c.position, c.text FROM chunks c JOIN sections s ON s.id = c.section ORDER BY c.id"
        )
        for row in rows:
            if CATALOGUE[row["act"]]["status"] == "repealed":
                continue  # Reached by reference, never by similarity.
            text = f"{CATALOGUE[row['act']]['name']}, section {row['n']}: {row['title']}\n{row['text']}"
            key = f"{row['act']}:{row['n']}:{row['position']}:{hashlib.sha256(text.encode()).hexdigest()[:10]}"
            wanted[key] = (text, {"act": row["act"], "n": row["n"]})

        existing = set()
        for page in index.list(namespace=self.namespace):
            existing.update(item.id for item in page.vectors)
        todo = [k for k in wanted if k not in existing]
        print(f"{len(wanted)} chunks: {len(todo)} to embed, {len(existing - wanted.keys())} to delete")
        for start in range(0, len(todo), EMBED_BATCH):
            keys = todo[start : start + EMBED_BATCH]
            vectors = self._embed_patiently([wanted[k][0] for k in keys])
            index.upsert(
                vectors=[{"id": k, "values": v, "metadata": wanted[k][1]} for k, v in zip(keys, vectors)], namespace=self.namespace
            )
            print(f"  {min(start + EMBED_BATCH, len(todo))}/{len(todo)}", flush=True)
        stale = sorted(existing - wanted.keys())
        for start in range(0, len(stale), 500):
            index.delete(ids=stale[start : start + 500], namespace=self.namespace)


# ---------------------------------------------------------------------------
# Combined search
# ---------------------------------------------------------------------------
library = Library()
vectors = VectorIndex()
vectors.ready = bool(_read_data("status.json", {}).get("vectors"))


# A change reported for a whole Act is worth a note on each of its sections only
# while it is news.
ACT_NEWS_DAYS = 180


def _is_recent(day):
    try:
        return (date.today() - date.fromisoformat(day)).days <= ACT_NEWS_DAYS
    except ValueError:
        return False


def notices_for(act, number):
    """Amendments a reader of this section should know about."""
    found = []
    for update in UPDATES:
        for affected in update["affects"]:
            if affected["act"] != act or not affected.get("note") or number not in (affected.get("sections") or [number]):
                continue
            if update.get("auto") and not affected.get("sections") and not _is_recent(update["date"]):
                continue
            found.append({"note": affected["note"], "date": update["date"], "id": update["id"], "source": update["source"], "auto": bool(update.get("auto"))})
    changed = AUTO_CHANGED.get(f"{act}:{number}")
    if changed:
        found.append(
            {
                "note": "The text of this section was updated automatically and has not been reviewed by a person.",
                "date": changed, "id": f"text-{act}-{number}", "auto": True, "textOnly": True,
                "source": {"label": "Compare with India Code", "url": "https://www.indiacode.nic.in/"},
            }
        )
    return found


def act_line(code):
    """One phrase on whether the Act is in force, for the reader and the model."""
    meta = CATALOGUE[code]
    if meta["status"] == "repealed":
        return f"Repealed from 1 July 2024. Applies to offences committed before that date. Replaced by the {CATALOGUE[meta['replaced_by']]['short']}."
    if meta["status"] == "partly in force":
        return "Being brought into force in phases."
    if meta["status"] == "check commencement":
        return "Added automatically. LawPal has not confirmed that it is in force."
    return "In force."


def describe(section, query=""):
    text, trimmed = library.passage(section, query)
    meta = CATALOGUE[section["act"]]
    return {
        "act": section["act"],
        "actName": meta["name"],
        "short": meta["short"],
        "n": section["n"],
        "kind": "Article" if section["act"] == "COI" else "Section",
        "title": section["title"],
        "text": text,
        "trimmed": trimmed,
        "status": meta["status"],
        "statusLine": act_line(section["act"]),
        "notices": notices_for(section["act"], section["n"]),
    }


# Personal law depends on religion, so an Act for one community is a wrong answer
# for another.
_COMMUNITY = [
    (re.compile(r"\b(muslim|islam\w*|talaq|nikah|mehr|iddat|shariat)\b", re.I), {"HMA", "HSA", "HAMA"}),
    (re.compile(r"\b(christian|parsi|jew|jewish)\b", re.I), {"HMA", "HSA", "HAMA", "MWPRDA", "MWPRMA"}),
    (re.compile(r"\b(hindu|sikh|jain|buddhist)\b", re.I), {"MWPRDA", "MWPRMA"}),
]


def _topics_for(text, references):
    """A section named in the question decides the topic; stray phrases do not."""
    if references:
        refs = {f"{a}:{n}" for ref in references for a, n in [ref, *successors(*ref)]}
        return [t["id"] for t in TOPICS.values() if refs & set(t["anchors"])][:2]
    return detect_topics(text)


def mode_of_topic(topic_id):
    group = TOPICS[topic_id]["group"]
    return next((m["id"] for m in MODES.values() if group in m["groups"]), "all")


# How many of a topic's sections, in the order topics.json lists them, are always read.
ESSENTIALS = 2


def _keep_essentials(chosen, topic_ids, anchored, excluded_acts):
    """Make sure the main sections of the topic are among those the model reads. What
    a witness must do is not found by the words a witness uses."""
    chosen = list(chosen)
    if not topic_ids:
        return chosen
    rows = [library.section(*ref.split(":")) for ref in TOPICS[topic_ids[0]]["anchors"][:ESSENTIALS]]
    essential = [r["id"] for r in rows if r and not r["state"] and r["act"] not in excluded_acts]
    for section_id in essential:
        if section_id in chosen:
            continue
        # Give up the lowest-ranked section, sparing the best match and, if possible, the topic's own.
        places = [i for i in range(len(chosen) - 1, 0, -1) if chosen[i] not in essential]
        spare = next((i for i in places if chosen[i] not in anchored), places[0] if places else None)
        if spare is not None:
            chosen[spare] = section_id
    return chosen


def search(question, extra_queries=(), limit=6, earlier=(), mode="all"):
    """Return the sections most likely to answer the question, best first.

    `earlier` is what the person asked before, oldest first. "Which court do I go
    to?" means nothing alone, so when the question names no topic or section of its
    own, it is searched as part of what came before.

    `mode` leans the results towards the Acts of the chat the person chose. It
    never hides others: people do ask about a bounced cheque in the family chat.
    """
    library.use_latest()
    combined = " ".join([question, *extra_queries])
    # Restatements come from a model, and models invent section numbers. Only a number
    # the person wrote can pin a section to the top or decide the topic.
    # int() also reads the digits of Indian scripts.
    written = {int(n) for n in re.findall(r"\d+", question)}
    references = [ref for ref in parse_references(combined) if int(re.match(r"\d+", ref[1])[0]) in written]
    wants_old_law = any(CATALOGUE[act]["status"] == "repealed" for act, _ in references)
    named_acts = {act for act, _ in references} | {ALIASES[m.lower()] for m in _NAMED_ACT.findall(combined)}
    topic_ids = _topics_for(question, references) or _topics_for(combined, references)
    queries = [question, *extra_queries]
    if not topic_ids and not references and earlier:
        # The latest question that had a topic. An older one may be a different matter.
        topic_ids = next((found for text in reversed(earlier) if (found := detect_topics(text))), [])
        if not extra_queries:
            about = TOPICS[topic_ids[0]]["label"] if topic_ids else earlier[-1][:300]
            extra_queries = queries = [f"{question} {about}"]
            combined = queries[0]
        else:
            # The planner has said what the short question means. Its bare words only add noise.
            queries = list(extra_queries)

    # A question that clearly belongs to another chat is answered on its own terms.
    elsewhere = topic_ids and all(mode_of_topic(t) != mode for t in topic_ids)
    favoured = set() if elsewhere else set(MODES[mode]["acts"])

    scores, order, anchored = {}, [], set()

    def vote(section_ids, weight):
        for rank, section_id in enumerate(section_ids):
            scores[section_id] = scores.get(section_id, 0) + weight / (RRF_K + rank)

    # 1. Named sections go first, replacements ahead of what they replaced.
    for act, number in references:
        for ref in [*successors(act, number), (act, number)]:
            row = library.section(*ref)
            if row and not row["state"] and row["id"] not in order:
                order.append(row["id"])

    # 2. Sections that govern a recognised everyday problem, ranked by the question.
    for position, topic_id in enumerate(topic_ids):
        rows = [library.section(*a.split(":")) for a in TOPICS[topic_id]["anchors"]]
        ids = [r["id"] for r in rows if r and not r["state"]]
        anchored.update(ids)
        by_question = [s for s, _, _ in library.keyword(combined, only_sections=ids)]
        weight = 1.6 if position == 0 else 0.9
        vote(ids, weight * 0.35)
        vote(by_question, weight * 0.8)

    # 3. Keyword and vector search, once per phrasing.
    for query in queries:
        vote([s for s, _, _ in library.keyword(query)], 1.0)
        vote([s for s, _, _ in library.keyword(query, headings_only=True)], 0.8)
    # Meaning, not words: Pinecone finds "lessor shall refund" for "landlord kept my
    # deposit", and takes the question in the language it was asked in.
    for refs in vectors.query(queries):
        rows = [library.section(*ref) for ref in refs]
        vote([r["id"] for r in rows if r and not r["state"]], VECTOR_WEIGHT)

    other_community = set().union(*(acts for pattern, acts in _COMMUNITY if pattern.search(combined))) - named_acts
    ranked = {}
    for section_id, score in scores.items():
        row = library.section_by_id(section_id)
        if row["act"] in other_community:
            continue
        if CATALOGUE[row["act"]]["status"] == "repealed" and not wants_old_law:
            score *= REPEALED_WEIGHT
        if row["act"] in SPECIALIST_ACTS and row["act"] not in named_acts and section_id not in anchored:
            score *= SPECIALIST_WEIGHT
        if row["title"].lower().startswith(("definition", "interpretation")):
            score *= DEFINITIONS_WEIGHT
        if row["act"] in favoured:
            score *= MODE_WEIGHT
        ranked[section_id] = score
    order += [s for s in sorted(ranked, key=lambda s: -ranked[s]) if s not in order]

    order = _keep_essentials(order[:limit], [] if references else topic_ids, anchored, other_community)
    sections = [describe(library.section_by_id(s), combined) for s in order]
    return {"sections": sections, "topics": topic_ids, "references": references}


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "build":
        print(library._ensure())
    elif command == "embed":
        import updater

        vectors.read_env()
        # Run as a script, this file is a second copy of the module updater uses.
        updater.retrieval.vectors.read_env()
        updater.check_vectors()
    elif command == "search" and len(sys.argv) > 2:
        result = search(" ".join(sys.argv[2:]))
        print("topics:", ", ".join(result["topics"]) or "none")
        for s in result["sections"]:
            print(f"  {s['short']} {s['n']}: {s['title']}")
    else:
        print("usage: python retrieval.py build | embed | search <question>")
        return 2
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    sys.exit(main())
