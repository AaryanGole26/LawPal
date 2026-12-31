"""LawPal API.

POST /chat                 answer a question; streams server-sent events when asked to
POST /suggestions          openers for an empty chat, shaped by recent questions
GET  /library              every Act in the corpus
GET  /library/<act>        an Act's sections
GET  /library/<act>/<n>    one section, with amendments and what it replaced
GET  /library/search       keyword search
GET  /convert              old criminal code section to the new one
GET  /changes              recent changes in the law, and when they were last checked
POST /submit-form          contact form
GET  /health               what is configured

Conversations are not stored here. The client keeps them (in the browser, or in the
user's own Supabase rows) and sends the recent turns with each question, so the
server can restart or run several workers without anyone losing a chat.
"""
import json
import logging
import os
import re
import uuid

import dotenv

dotenv.load_dotenv()

import requests  # noqa: E402
from flask import Flask, Response, jsonify, request, stream_with_context  # noqa: E402
from flask_cors import CORS  # noqa: E402
from werkzeug.exceptions import HTTPException  # noqa: E402
from werkzeug.middleware.proxy_fix import ProxyFix  # noqa: E402

import identity  # noqa: E402
import llm  # noqa: E402
import recommend  # noqa: E402
import retrieval  # noqa: E402
import updater  # noqa: E402
from caselaw import CaseLawClient, CaseLawError  # noqa: E402
from ecourts import (  # noqa: E402
    BudgetExceeded,
    ECourtsClient,
    ECourtsError,
    case_to_prompt_context,
    case_url,
    find_cnrs,
    matches_parties,
    pick_best_result,
)
from identity import AuthInvalid, AuthUnavailable  # noqa: E402

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger(__name__)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 256 * 1024
app.json.sort_keys = False

if os.getenv("TRUST_PROXY") == "1":
    # Only behind a known proxy (Railway, Render...); otherwise X-Forwarded-For
    # could be forged to dodge per-IP rate limits.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

DEFAULT_ORIGINS = "https://law-pal.vercel.app,http://localhost:5173,http://127.0.0.1:5173"
CORS(
    app,
    resources={
        r"/*": {
            "origins": [o.strip() for o in os.getenv("CORS_ORIGINS", DEFAULT_ORIGINS).split(",") if o.strip()],
            "methods": ["GET", "POST", "OPTIONS"],
            "allow_headers": ["Content-Type", "Authorization", "X-Guest-ID"],
        }
    },
)

MAX_QUERY_CHARS = 4000
MAX_HISTORY_MESSAGES = 20
MAX_HISTORY_MESSAGE_CHARS = 6000
CHAT_LIMIT_PER_MINUTE = int(os.getenv("CHAT_LIMIT_PER_MINUTE", "20"))
CONTACT_LIMIT_PER_MINUTE = int(os.getenv("CONTACT_LIMIT_PER_MINUTE", "5"))
READ_LIMIT_PER_MINUTE = int(os.getenv("READ_LIMIT_PER_MINUTE", "120"))

ecourts_client = ECourtsClient.from_env()
caselaw_client = CaseLawClient.from_env()
rate_limiter = identity.RateLimiter()


def error_response(status, code, message, retry_after=None):
    response = jsonify({"error": message, "code": code})
    response.status_code = status
    if retry_after:
        response.headers["Retry-After"] = str(retry_after)
    return response


def rate_limited():
    return error_response(429, "RATE_LIMITED", "Too many requests. Please wait a minute and try again.", 60)


def resolve_identity():
    """Return (key, is_signed_in).

    Guests are namespaced so a guest id can never be mistaken for a user's.
    """
    token = identity.bearer_token()
    if token:
        try:
            return f"user:{identity.verify_supabase_token(token)}", True
        except AuthUnavailable as exc:
            logger.warning("Could not verify login, continuing as guest: %s", exc)
    guest_id = request.headers.get("X-Guest-ID", "")
    if identity.UUID_RE.match(guest_id):
        return f"guest:{guest_id.lower()}", False
    return f"guest-ip:{request.remote_addr}", False


# ---------------------------------------------------------------------------
# Live lookups
# ---------------------------------------------------------------------------
def _search_params(case):
    params = {}
    for api_name, key in (("petitioners", "petitioner"), ("respondents", "respondent")):
        value = case.get(key)
        if isinstance(value, str) and value.strip():
            params[api_name] = value.strip()[:200]
    if case.get("court_level") in ("SC", "HC", "DC"):
        params["courtLevels"] = case["court_level"]
    return params


def _case_card(case):
    return {
        "cnr": case["cnr"],
        "title": case["title"],
        "status": case["status"],
        "decisionDate": case["decisionDate"],
        "nextHearingDate": case["nextHearingDate"],
        "court": case["courtName"],
        "url": case_url(case["cnr"]),
    }


NOT_CHECKED = "This answer could not be checked against current court records."


def lookup_case(question, planned_case, who):
    """Fetch a live court record. Returns (prompt context, cards, notice).

    No failure here may break the chat; the model is told what could not be
    checked instead.
    """
    cnrs = find_cnrs(question)
    if not ecourts_client.configured or not (cnrs or planned_case):
        return "", [], None
    try:
        if cnrs:
            case = ecourts_client.get_case(cnrs[0], who)
        else:
            # Only pay for case detail once the parties actually match.
            results = ecourts_client.search_cases(_search_params(planned_case), who)
            matching = [r for r in results if matches_parties(r, planned_case.get("petitioner"), planned_case.get("respondent"))]
            best = pick_best_result(matching)
            if not best:
                return (
                    "A search of eCourts found no case matching those details. Say so plainly and do not guess at a judgment. "
                    "Do not say that no such case exists; the name may be spelled differently.",
                    [],
                    "No matching case was found on eCourts.",
                )
            case = ecourts_client.get_case(best["cnr"], who)
    except BudgetExceeded:
        logger.warning("Daily lookup budget reached (spent today: Rs %.2f)", ecourts_client.store.spent_today())
        return (
            "A live court check was needed but is not available right now. Say so, and do not guess at a judgment.",
            [],
            "The daily limit for live court checks has been reached, so this answer could not be checked against current records.",
        )
    except ECourtsError as exc:
        return f"A live court check failed ({exc.message}). Say the judgment could not be verified, and do not guess at it.", [], NOT_CHECKED
    except Exception as exc:
        # For example a read-only filesystem preventing the cache from opening.
        logger.error("eCourts lookup failed unexpectedly: %s", exc, exc_info=True)
        return "A live court check failed. Say the judgment could not be verified, and do not guess at it.", [], NOT_CHECKED
    return case_to_prompt_context(case), [_case_card(case)], None


def lookup_judgments(phrase, who):
    """Search case law. Returns (judgments, notice)."""
    if not phrase or not caselaw_client.configured:
        return [], None
    try:
        return caselaw_client.search(phrase, ecourts_client, who), None
    except BudgetExceeded:
        return [], "The daily limit for case-law searches has been reached, so this answer rests on the statutes alone."
    except CaseLawError:
        return [], "Case-law search is not responding, so this answer rests on the statutes alone."
    except Exception as exc:
        logger.error("Case-law lookup failed unexpectedly: %s", exc, exc_info=True)
        return [], None


# ---------------------------------------------------------------------------
# Chat
# ---------------------------------------------------------------------------
class BadRequest(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def read_history(data):
    """The recent turns the client sent, reduced to what is safe to reuse."""
    history = data.get("history", [])
    if not isinstance(history, list):
        raise BadRequest("INVALID_HISTORY", "history must be a list.")
    clean = []
    for message in history[-MAX_HISTORY_MESSAGES:]:
        if not isinstance(message, dict) or message.get("role") not in ("user", "bot"):
            continue
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            continue
        item = {"role": message["role"], "content": content[:MAX_HISTORY_MESSAGE_CHARS]}
        offered = message.get("followUps")
        if isinstance(offered, list):
            item["followUps"] = [{"q": f["q"]} for f in offered[:5] if isinstance(f, dict) and isinstance(f.get("q"), str)]
        clean.append(item)
    return clean


def read_mode(data):
    """The chat the person chose. Anything unknown is the general one."""
    mode = data.get("mode") if isinstance(data, dict) else None
    return mode if isinstance(mode, str) and mode in retrieval.MODES else "all"


def better_mode(topics, mode):
    """Another chat that suits the question better, or None."""
    if mode == "all" or not topics:
        return None
    suited = [retrieval.mode_of_topic(t) for t in topics]
    if mode in suited or suited[0] == "all":
        return None
    return {"id": suited[0], "label": retrieval.MODES[suited[0]]["label"]}


_PLEASANTRY = re.compile(
    r"\W*(?:(?:hi+|hello|hey|namaste|namaskar|good (?:morning|afternoon|evening|night)|thanks?(?: you)?|thank u|ty|ok(?:ay)?|bye|great|cool|nice|got it|so much|a lot|very much|lawpal|there|नमस्ते|धन्यवाद|शुक्रिया|नमस्कार)\W*)+", re.I
)


def is_smalltalk(question, history, plan):
    """Whether to skip the law and just chat.

    The planner is a small model and gets this wrong, and the two mistakes are not
    equal: looking up the law for a joke wastes a second, while chatting to someone
    who has just seen a murder fails them. So its word is taken only when nothing
    else points to a legal question, and inside a conversation only for a greeting
    or thanks.
    """
    if plan["kind"] == "legal" or plan["queries"] or find_cnrs(question):
        return False
    if retrieval.parse_references(question) or retrieval.detect_topics(question) or retrieval.detect_topics(plan["english"]):
        return False
    return not history or bool(_PLEASANTRY.fullmatch(question))


def prepare(question, history, who, signed_in, mode="all"):
    """Everything that happens before the model starts writing."""
    plan = llm.plan(question, history, mode)
    notice = None
    if is_smalltalk(question, history, plan):
        return {"legal": False, "smalltalk": True, "sections": [], "topics": [], "judgments": [], "cases": [], "notice": None, "case_context": "", "offences": [], "notes": []}

    earlier = [m["content"] for m in history if m["role"] == "user"]
    # The translation comes first: it is what the everyday-problem map can read.
    translated = plan["english"] if plan["english"].casefold() != question.casefold() else ""
    found = retrieval.search(question, [q for q in (translated, *plan["queries"]) if q], earlier=earlier, mode=mode)

    # Lookups are billed, so they are limited to signed-in users.
    case_context, cases, judgments = "", [], []
    if signed_in:
        case_context, cases, notice = lookup_case(question, plan["case"], who)
        judgments, judgment_notice = lookup_judgments(plan["judgments"], who)
        notice = notice or judgment_notice
    elif ecourts_client.configured and (find_cnrs(question) or plan["case"]):
        notice = "Log in to check this case against live court records."
    elif caselaw_client.configured and plan["judgments"]:
        notice = "Log in to search court judgments on this point."

    named = [(s["act"], s["n"]) for s in found["sections"][:3] if s["act"] == "BNS"]
    offences = [o for ref in named for o in retrieval.offences_for(*ref)][:6]
    return {
        "legal": plan["kind"] == "legal", "smalltalk": False, "sections": found["sections"], "topics": found["topics"], "judgments": judgments,
        "cases": cases, "notice": notice, "case_context": case_context, "offences": offences,
        "notes": [retrieval.TOPICS[t]["note"] for t in found["topics"] if retrieval.TOPICS[t].get("note")],
    }


def answer_events(question, history, who, signed_in, mode="all"):
    """Yield (event, data) pairs: sources, then deltas, then done."""
    context = prepare(question, history, who, signed_in, mode)
    sections = context["sections"]
    if context["smalltalk"]:
        messages = llm.build_smalltalk(question, history)
    else:
        yield "sources", {"sources": sections, "judgments": context["judgments"], "cases": context["cases"]}
        messages = llm.build_messages(question, history, sections, context["judgments"], context["case_context"], context["offences"], mode, context["notes"])

    stream = llm.AnswerStream(len(sections))
    for piece in llm.stream_completion(messages):
        text = stream.feed(piece)
        if text:
            yield "delta", {"text": text}

    answer, proposed = stream.finish()
    if not answer:
        raise llm.LLMError("The model returned no answer text")
    answer = llm.add_missing_citations(answer, sections)
    extra, unknown = llm.check_references(answer, sections) if not context["smalltalk"] else ([], [])
    notice = context["notice"]
    if unknown:
        logger.warning("Answer cited sections that do not exist: %s", unknown)
        warning = f"This answer mentions {', '.join(unknown)}, which LawPal could not find in the law. Treat that part with caution."
        notice = f"{notice} {warning}" if notice else warning
    used = {int(n) for n in re.findall(r"\[(\d{1,2})\]", answer)}
    # What the model was shown: the law, the conversation and the question.
    figures = [] if context["smalltalk"] else llm.unsupported_figures(answer, " ".join(m["content"] for m in messages[1:]))
    if context["legal"] and not used and len(answer) > UNCITED_CHARS:
        figures = []
        warning = "This answer does not cite any law, so LawPal cannot back it up. Check it with a lawyer or free legal aid (15100) before you act on it."
        notice = f"{notice} {warning}" if notice else warning
    if figures:
        logger.warning("Answer has figures that are not in its sources: %s", figures)
        warning = f"LawPal did not find this in the law it read: {', '.join(figures)}. Treat it as a suggestion, not a legal rule."
        notice = f"{notice} {warning}" if notice else warning
    yield "done", {
        "response": answer,
        "sources": sections if used or context["legal"] else [],
        "cited": sorted(used),
        "alsoMentioned": extra,
        "judgments": context["judgments"],
        "cases": context["cases"],
        "notice": notice,
        "topics": [{"id": t, "label": retrieval.TOPICS[t]["label"]} for t in context["topics"]],
        "betterMode": better_mode(context["topics"], mode),
        "help": recommend.help_for(question, context["topics"]),
        "urgent": recommend.is_urgent(question),
        "followUps": [] if context["smalltalk"] else recommend.follow_ups(question, answer, history, context["topics"], proposed),
    }


# A longer answer than this with no citation is making claims it does not support.
UNCITED_CHARS = 350
LLM_DOWN = "The assistant could not answer right now. Please try again."


def _sse(event, data):
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.route("/chat", methods=["POST"])
def chat():
    data = request.get_json(silent=True)
    question = data.get("query") if isinstance(data, dict) else None
    if not isinstance(question, str) or not question.strip():
        return error_response(400, "NO_QUERY", "Type a question first.")
    question = question.strip()
    if len(question) > MAX_QUERY_CHARS:
        return error_response(400, "QUERY_TOO_LONG", f"Please keep your question under {MAX_QUERY_CHARS} characters.")
    try:
        history = read_history(data)
    except BadRequest as exc:
        return error_response(400, exc.code, exc.message)

    mode = read_mode(data)

    # A token that Supabase actively rejects is an error, not a downgrade to guest.
    try:
        who, signed_in = resolve_identity()
    except AuthInvalid:
        return error_response(401, "LOGIN_REQUIRED", "Your session has expired. Please log in again.")
    if not rate_limiter.allow(f"chat:{who}", CHAT_LIMIT_PER_MINUTE) or not rate_limiter.allow(
        f"chat-ip:{request.remote_addr}", CHAT_LIMIT_PER_MINUTE * 3
    ):
        return rate_limited()

    if data.get("stream") is True:

        def generate():
            try:
                for event, payload in answer_events(question, history, who, signed_in, mode):
                    yield _sse(event, payload)
            except llm.LLMError as exc:
                logger.error("Could not generate an answer: %s", exc)
                yield _sse("error", {"error": LLM_DOWN, "code": "LLM_UNAVAILABLE"})
            except Exception as exc:
                reference = uuid.uuid4().hex[:12]
                logger.error("Unhandled error %s while streaming", reference, exc_info=exc)
                yield _sse("error", {"error": f"Something went wrong (ref {reference}).", "code": "INTERNAL_ERROR"})

        # X-Accel-Buffering stops nginx-style proxies holding the stream back.
        headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
        return Response(stream_with_context(generate()), mimetype="text/event-stream", headers=headers)

    try:
        for event, payload in answer_events(question, history, who, signed_in, mode):
            if event == "done":
                return jsonify(payload)
    except llm.LLMError as exc:
        logger.error("Could not generate an answer: %s", exc)
    return error_response(502, "LLM_UNAVAILABLE", LLM_DOWN)


@app.route("/suggestions", methods=["POST"])
def suggestions():
    if not rate_limiter.allow(f"read:{request.remote_addr}", READ_LIMIT_PER_MINUTE):
        return rate_limited()
    data = request.get_json(silent=True)
    recent = data.get("recent") if isinstance(data, dict) else None
    recent = [q[:500] for q in recent if isinstance(q, str)] if isinstance(recent, list) else []
    return jsonify({"suggestions": recommend.openers(recent, mode=read_mode(data))})


# ---------------------------------------------------------------------------
# Library
# ---------------------------------------------------------------------------
@app.before_request
def limit_reads():
    retrieval.library.use_latest()
    if request.path.startswith(("/library", "/convert", "/changes")) and request.method == "GET":
        if not rate_limiter.allow(f"read:{request.remote_addr}", READ_LIMIT_PER_MINUTE):
            return rate_limited()


def _cached(payload, seconds=3600):
    response = jsonify(payload)
    response.headers["Cache-Control"] = f"public, max-age={seconds}"
    return response


@app.route("/library", methods=["GET"])
def library_index():
    acts = [
        {"code": code, "name": m["name"], "short": m["short"], "year": m["year"], "domain": m["domain"], "status": m["status"], "statusLine": retrieval.act_line(code)}
        for code, m in list(retrieval.CATALOGUE.items())
    ]
    return _cached({"acts": acts, "refreshed": retrieval.MANIFEST["refreshed"]})


@app.route("/library/search", methods=["GET"])
def library_search():
    text = request.args.get("q", "").strip()[:300]
    act = request.args.get("act", "").upper() or None
    if act and act not in retrieval.CATALOGUE:
        return error_response(404, "ACT_NOT_FOUND", "That Act is not in the library.")
    results = []

    def add(row):
        meta = retrieval.CATALOGUE[row["act"]]
        if (row["act"], row["n"]) not in {(r["act"], r["n"]) for r in results}:
            snippet = row["text"][:220].rsplit(" ", 1)[0]
            results.append({"act": row["act"], "short": meta["short"], "n": row["n"], "title": row["title"], "status": meta["status"], "snippet": snippet})

    if text:
        for ref in retrieval.parse_references(text):
            for target in [ref, *retrieval.successors(*ref)]:
                row = retrieval.library.section(*target)
                if row and (not act or row["act"] == act):
                    add(row)
        for section_id, _, _ in retrieval.library.keyword(text, limit=20, act=act):
            add(retrieval.library.section_by_id(section_id))
    return jsonify({"results": results[:20]})


@app.route("/library/<act>", methods=["GET"])
def library_act(act):
    act = act.upper()
    meta = retrieval.CATALOGUE.get(act)
    if not meta:
        return error_response(404, "ACT_NOT_FOUND", "That Act is not in the library.")
    chapters = []
    for row in retrieval.library.contents(act):
        if not chapters or chapters[-1]["title"] != row["chapter"]:
            chapters.append({"title": row["chapter"], "sections": []})
        chapters[-1]["sections"].append({"n": row["n"], "title": row["title"], "state": row["state"]})
    updates = [u for u in retrieval.UPDATES if any(a["act"] == act for a in u["affects"])]
    return _cached({"code": act, **meta, "statusLine": retrieval.act_line(act), "chapters": chapters, "updates": updates})


@app.route("/library/<act>/<number>", methods=["GET"])
def library_section(act, number):
    act = act.upper()
    row = retrieval.library.section(act, number.upper()) if act in retrieval.CATALOGUE else None
    if not row:
        return error_response(404, "SECTION_NOT_FOUND", "That section is not in the library.")
    previous, following = retrieval.library.neighbours(row["id"], act)
    section = retrieval.describe(row)
    section.update(text=row["text"], trimmed=False, chapter=row["chapter"], state=row["state"], offences=retrieval.offences_for(act, row["n"]))
    section["previous"] = dict(previous) if previous else None
    section["next"] = dict(following) if following else None
    section["replacedBy"] = [
        {"act": a, "short": retrieval.CATALOGUE[a]["short"], "n": n, "title": retrieval.library.section(a, n)["title"]}
        for a, n in retrieval.successors(act, row["n"])
    ]
    return _cached(section)


@app.route("/convert", methods=["GET"])
def convert():
    result = retrieval.convert(request.args.get("act", "IPC"), request.args.get("section", ""))
    if not result:
        return error_response(404, "SECTION_NOT_FOUND", "That section is not in the old code.")
    return _cached(result)


@app.route("/changes", methods=["GET"])
def changes():
    updates = sorted(retrieval.UPDATES, key=lambda u: u["date"] if len(u["date"]) > 4 else f"{u['date']}-12-31", reverse=True)
    named = [{**u, "affects": [{"act": a["act"], "short": retrieval.CATALOGUE[a["act"]]["short"], "sections": a.get("sections", [])} for a in u["affects"] if a["act"] in retrieval.CATALOGUE]} for u in updates]
    return _cached({"changes": named, **{k: retrieval.MANIFEST[k] for k in ("refreshed", "checked", "newsChecked", "acts", "sections")}, "byMeaning": retrieval.vectors.configured and retrieval.vectors.ready}, seconds=600)


# ---------------------------------------------------------------------------
# Contact form
# ---------------------------------------------------------------------------
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CONTACT_LIMITS = {"firstName": 100, "lastName": 100, "email": 254, "subject": 200, "message": 5000}


def save_contact(row):
    if not identity.SUPABASE_URL or not identity.SUPABASE_KEY:
        raise RuntimeError("Supabase is not configured")
    response = requests.post(
        f"{identity.SUPABASE_URL}/rest/v1/user_forms",
        json=row,
        headers={
            "apikey": identity.SUPABASE_KEY,
            "Authorization": f"Bearer {identity.SUPABASE_KEY}",
            # Anonymous visitors may insert but must not read the table back.
            "Prefer": "return=minimal",
        },
        timeout=10,
    )
    response.raise_for_status()


@app.route("/submit-form", methods=["POST"])
def submit_form():
    if not rate_limiter.allow(f"contact:{request.remote_addr}", CONTACT_LIMIT_PER_MINUTE):
        return rate_limited()
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return error_response(400, "INVALID_REQUEST", "Request must be JSON.")

    # Only known fields reach the database, whatever the client sends.
    row = {}
    for field, max_length in CONTACT_LIMITS.items():
        value = data.get(field)
        if not isinstance(value, str) or not value.strip():
            return error_response(400, "MISSING_FIELDS", "Please fill in every field.")
        if len(value) > max_length:
            return error_response(400, "FIELD_TOO_LONG", f"{field} must be at most {max_length} characters.")
        row[field] = value.strip()
    if not EMAIL_RE.match(row["email"]):
        return error_response(400, "INVALID_EMAIL", "Please enter a valid email address.")
    try:
        save_contact(row)
    except Exception as exc:
        logger.error("Could not store contact form: %s", type(exc).__name__)
        return error_response(503, "FORM_NOT_SAVED", "We could not save your message. Please try again later.")
    return jsonify({"message": "Message sent."}), 201


# ---------------------------------------------------------------------------
# Health and errors
# ---------------------------------------------------------------------------
@app.route("/health", methods=["GET"])
def health():
    return jsonify(
        {
            "status": "ok",
            "groq": bool(os.getenv("GROQ_API")),
            "pinecone": retrieval.vectors.configured,
            "supabase": bool(identity.SUPABASE_URL and identity.SUPABASE_KEY),
            "ecourts": ecourts_client.configured,
            "caselaw": caselaw_client.configured,
            "models": llm.models_in_use(),
            "corpus": retrieval.MANIFEST,
            "updates": updater.summary(),
        }
    )


@app.errorhandler(HTTPException)
def handle_http_error(exc):
    return error_response(exc.code, exc.name.upper().replace(" ", "_"), exc.description)


@app.errorhandler(Exception)
def handle_unexpected_error(exc):
    reference = uuid.uuid4().hex[:12]
    logger.error("Unhandled error %s on %s", reference, request.path, exc_info=exc)
    return error_response(500, "INTERNAL_ERROR", f"Something went wrong (ref {reference}).")


# Build the search index before the first request rather than during it.
retrieval.library._ensure()
updater.start()

if __name__ == "__main__":
    # Containers must set HOST=0.0.0.0 to be reachable from outside.
    app.run(host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "5050")), threaded=True)
