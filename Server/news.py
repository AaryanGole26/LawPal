"""Looks for changes in the law that the statute text does not show yet.

Amendments, start dates and rules are announced weeks or months before they reach
a consolidated Act. Once a day a model with web search is asked what has changed.
Its word is not enough: an item is kept only if

  * it links to a government or PRS Legislative Research page,
  * the search returned that page, or this server can open it, and
  * the page itself names the Act the item is about.

What passes is still shown as unreviewed, and the answering model is told to treat
it as a reported change to check, not as the law. Changes a person has confirmed
belong in corpus/updates.json.
"""
import hashlib
import html
import json
import logging
import os
import re
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urljoin, urlsplit

import requests

import llm
import recommend
import retrieval
import updater

logger = logging.getLogger(__name__)

TRUSTED = re.compile(r"(?:^|\.)(?:gov\.in|nic\.in|prsindia\.org)$")
LOOK_BACK_DAYS = 60
KEEP = 150
MAX_PAGE_BYTES = 3_000_000
TIMEOUT_SECONDS = 180

# Everything is covered every day in outline, and one of these in depth.
AREAS = [
    "criminal law, police and evidence (BNS, BNSS, BSA, POCSO, NDPS)",
    "labour law and social security (the four labour codes, provident fund, gratuity, maternity)",
    "consumer protection, e-commerce and real estate (RERA)",
    "income tax and GST",
    "data protection, information technology and online gaming",
    "marriage, divorce, adoption, succession and senior citizens",
    "motor vehicles, road accidents and driving licences",
    "companies, insolvency, MSMEs, cheques and contracts",
    "right to information, legal aid, constitutional amendments and government services",
    "intellectual property, environment, health and food safety",
]

PROMPT = """Today is {today}. Search the web for changes in India's CENTRAL law announced or taking effect since {since}: Acts passed, amendments, start dates notified, rules made, and Supreme Court judgments that strike down or rewrite a provision. Cover the most important ones overall, and look closely at {area}.

Use official pages: pib.gov.in, egazette.gov.in, indiacode.nic.in, ministry sites ending in gov.in, sci.gov.in, or prsindia.org. Open the page before you rely on it. Leave out Bills that have not been passed, proposals, speeches, schemes with no legal effect, State laws, and anything you could not confirm on such a page.

Reply with JSON only, a list of at most 8 items, or [] if there is nothing:
[{{"date": "YYYY-MM-DD the change takes effect, or was announced if no start date is given",
   "title": "under 90 characters, plain words",
   "summary": "one or two plain sentences: what changed and who it affects, and say if the start date is not known",
   "act": "full name of the Act that changed",
   "sections": ["section numbers that changed, or empty"],
   "url": "the official page"}}]"""


def _key(url):
    """An address without the parts that vary between links to the same page."""
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower().removeprefix("www.")
    query = "&".join(sorted(q for q in parts.query.lower().split("&") if re.match(r"(prid|id|billid|actid)=", q)))
    return f"{host}{parts.path.rstrip('/').lower()}?{query}"


def pages_seen(message):
    """{address: text} for every page the search tool returned."""
    pages = {}

    def add(url, *texts):
        if url:
            key = _key(url)
            pages[key] = " ".join([pages.get(key, ""), *(t for t in texts if t)])

    for tool in getattr(message, "executed_tools", None) or []:
        for result in getattr(getattr(tool, "search_results", None), "results", None) or []:
            add(result.url, result.title, result.content)
        for result in getattr(tool, "browser_results", None) or []:
            add(result.url, result.title, result.content)
        # Some models return one block of text with the addresses inside it. Each
        # address gets only the text up to the next one.
        output = getattr(tool, "output", None) or ""
        found = list(re.finditer(r"https?://[^\s\"'<>)\]】]+", output))
        for match, following in zip(found, [*found[1:], None]):
            add(match.group(0), output[max(0, match.start() - 200) if len(found) > 1 else 0 : following.start() if following else None])
    return pages


def _trusted(url):
    parts = urlsplit(url)
    return parts.scheme in ("http", "https") and parts.port in (None, 80, 443) and bool(TRUSTED.search((parts.hostname or "").lower()))


def open_page(url):
    """The words on a trusted page, or "" if it cannot be read. Never leaves the
    trusted sites, even when one of them redirects elsewhere."""
    try:
        for _ in range(4):
            if not _trusted(url):
                return ""
            with requests.get(url, timeout=20, stream=True, allow_redirects=False, headers={"User-Agent": "Mozilla/5.0 (compatible; LawPal)"}) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers["Location"])
                    continue
                if not response.ok or "html" not in response.headers.get("Content-Type", ""):
                    return ""
                body = b""
                for chunk in response.iter_content(1 << 16):
                    body += chunk
                    if len(body) > MAX_PAGE_BYTES:
                        break
            text = re.sub(r"(?is)<(script|style)\b.*?</\1>|<[^>]+>", " ", body.decode("utf-8", "replace"))
            return re.sub(r"\s+", " ", html.unescape(text))
    except (requests.RequestException, ValueError, KeyError) as exc:
        logger.info("Could not open %s: %s", url, type(exc).__name__)
    return ""


def read_items(content):
    """The last JSON list in a reply. Replies that used web search carry snippets of
    the pages before the answer, and those can contain brackets too."""
    decoder, position, found = json.JSONDecoder(), 0, None
    while (position := content.find("[", position)) >= 0:
        try:
            value, position = decoder.raw_decode(content, position)
        except ValueError:
            position += 1
            continue
        if isinstance(value, list) and all(isinstance(v, dict) for v in value):
            found = value
    if found is None:
        raise ValueError("The search reply had no list in it")
    return found


def _names_act(text, act):
    """True if the text mentions the Act, by its distinctive words."""
    words = [w for w in re.findall(r"[a-z]+", act.lower()) if len(w) > 3 and w not in ("code", "bill", "india", "indian", "amendment", "rules")]
    text = text.lower()
    return bool(words) and sum(w in text for w in words) >= max(1, round(len(words) * 0.7))


def _find_act(name):
    match = retrieval._NAMED_ACT.search(re.sub(r",?\s*\d{4}", "", name))
    return retrieval.ALIASES[match.group(1).lower()] if match else None


def _is_known(item, known):
    for old in known:
        if _key(old["source"]["url"]) == _key(item["url"]):
            return True
        same_day = old["date"][:7] == item["date"][:7]
        if recommend.similarity(old["title"], item["title"]) >= (0.45 if same_day else 0.65):
            return True
    return False


def accept(items, pages, known, today=None):
    """Turn the model's list into entries, dropping whatever cannot be backed up."""
    today = today or date.today()
    kept = []
    for raw in items if isinstance(items, list) else []:
        if not isinstance(raw, dict) or not all(isinstance(raw.get(k), str) and raw[k].strip() for k in ("date", "title", "summary", "act", "url")):
            continue
        item = {k: re.sub(r"\s+", " ", raw[k]).strip() for k in ("date", "title", "summary", "act", "url")}
        try:
            day = date.fromisoformat(item["date"])
        except ValueError:
            continue
        # A start date can be announced ahead, but not years ahead or long past.
        if not today - timedelta(days=200) <= day <= today + timedelta(days=550):
            continue
        if not _trusted(item["url"]):
            continue
        if re.search(r"[<>]", item["title"] + item["summary"]) or updater.SUSPICIOUS.search(item["title"] + " " + item["summary"]) or _is_known(item, [*known, *kept]):
            continue
        # Last, because it may mean opening the page.
        if not (_names_act(pages.get(_key(item["url"]), ""), item["act"]) or _names_act(open_page(item["url"]), item["act"])):
            logger.info("Dropped an unsupported change: %s", item["title"])
            continue

        code = _find_act(item["act"])
        affects = []
        if code:
            numbers = [re.sub(r"\(.*", "", str(n)).strip().upper() for n in raw.get("sections") or [] if isinstance(n, (str, int))]
            real = [n for n in dict.fromkeys(numbers) if retrieval.library.section(code, n)][:20]
            if real or not numbers:
                affects = [{"act": code, "sections": real, "note": f"Reported change: {item['summary'][:400]}"}]
        kept.append(
            {
                "id": f"auto-{hashlib.sha256(item['url'].encode()).hexdigest()[:10]}",
                "date": item["date"], "status": "reported", "title": item["title"][:140], "summary": item["summary"][:500],
                "affects": affects, "source": {"label": urlsplit(item["url"]).hostname.removeprefix("www."), "url": item["url"]},
                "auto": True, "found": today.isoformat(),
            }
        )
    return kept


def check():
    """Run one search. Returns True if it found something new, None if it cannot run."""
    status = updater.read_status()
    turn = int(status.get("news_turn") or 0)
    today = date.today()
    prompt = PROMPT.format(today=today.isoformat(), since=(today - timedelta(days=LOOK_BACK_DAYS)).isoformat(), area=AREAS[turn % len(AREAS)])
    if os.getenv("GROQ_API"):
        updater.save_status(news_tried=today.isoformat())
    try:
        message = llm.browse(prompt, timeout=TIMEOUT_SECONDS)
    except llm.NotConfigured:
        return None
    items = read_items(message.content or "")
    old = retrieval._read_data("news.json", [])
    new = accept(items, pages_seen(message), retrieval.UPDATES)
    if new:
        updater._write("news.json", (new + old)[:KEEP])
        retrieval.load()
    updater.save_status(news_turn=turn + 1, news_result={"proposed": len(items), "kept": len(new)}, news_checked=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    return bool(new)
