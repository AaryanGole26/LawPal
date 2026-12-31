"""What to ask next.

Two places need it: the questions under an answer, and the openers on an empty
chat. Both follow the same rules:

  * Only suggest what the library can answer. A suggestion that leads to "I could
    not find that" is worse than none.
  * Never suggest what was already asked or answered.
  * Cover different needs. A person with a bounced cheque needs a deadline, a
    document and a court, not three versions of the deadline.
  * Prefer needs that come early in a legal problem: deadlines expire.

Candidates come from the answering model (specific, in the user's language) and
from the hand-written topic map (reliable, English). The topic map also works
alone, so suggestions survive a model that ignores its instructions.
"""
import re

import retrieval
from retrieval import HELP, TOPICS

# What a person needs to know first. Missing a deadline cannot be undone.
KIND_PRIORITY = {"deadline": 1.0, "process": 0.8, "forum": 0.75, "documents": 0.7, "rights": 0.65, "remedy": 0.65, "defence": 0.5, "cost": 0.45}
KIND_WORDS = {
    "deadline": r"how (?:long|soon|many days|quickly|fast|much notice)|deadline|time limit|last date|when (?:is|do|does|must)",
    "documents": r"document|papers?|proof|evidence|attach|contain|certificate",
    "forum": r"which court|where (?:do|can|to)|who do i|authority|commission|tribunal",
    "cost": r"cost|fees?\b|lawyer|charge",
    "process": r"how (?:do|does|can|is)|steps|process|apply|register|what happens",
    "remedy": r"compensation|punishment|penalty|refund|interest|cancel|what if",
    "rights": r"\bcan\b|allowed|legal|entitled|rights?",
}
SIMILAR = 0.5


def kind_of(question):
    text = question.lower()
    return next((kind for kind, pattern in KIND_WORDS.items() if re.search(pattern, text)), "rights")


def _tokens(text):
    words = re.findall(r"[^\W_]+", text.lower())
    return {w[:6] for w in words if len(w) > 2 and w not in retrieval.STOPWORDS}


def _topic_words(topics):
    """Words every question on a topic shares. They say nothing about whether two
    questions ask the same thing."""
    return set().union(*(_tokens(" ".join([TOPICS[t]["label"], *TOPICS[t]["signals"]])) for t in topics), set())


def similarity(a, b, ignore=frozenset()):
    a, b = _tokens(a) - ignore, _tokens(b) - ignore
    return 2 * len(a & b) / (len(a) + len(b)) if a and b else 0.0


def is_english(text):
    letters = [c for c in text if c.isalpha()]
    return not letters or sum(c.isascii() for c in letters) / len(letters) > 0.8


def answerable(question):
    """True if the library has something on this. Only English can be judged, since
    the keyword index is English; other languages are trusted to the model."""
    if not is_english(question):
        return True
    if retrieval.detect_topics(question) or retrieval.parse_references(question):
        return True
    hits = retrieval.library.keyword(question, limit=3, headings_only=True)
    return bool(hits) and len(_tokens(question)) >= 2


def follow_ups(question, answer, history, topics, model_questions=(), limit=3):
    """Pick up to `limit` next questions as [{"q", "kind"}]."""
    asked = [m["content"] for m in history if m["role"] == "user"] + [question]
    offered = [s["q"] for m in history for s in m.get("followUps") or []]
    english = is_english(question)
    shared = _topic_words(topics)

    # The model sometimes slips into another language.
    candidates = [(q, kind_of(q), 1.0) for q in model_questions if not english or is_english(q)]
    if english:
        for position, topic_id in enumerate(topics):
            weight = 0.75 if position == 0 else 0.45
            candidates += [(f["q"], f["kind"], weight) for f in TOPICS[topic_id]["follow_ups"]]
        if topics:
            candidates += [(TOPICS[r]["starter"], "related", 0.25) for r in TOPICS[topics[0]]["related"]]

    covered = {kind_of(q) for q in asked}
    pool = []
    for text, kind, weight in candidates:
        if any(similarity(text, old, shared) >= SIMILAR for old in asked) or text in offered:
            continue
        if not answerable(text):
            continue
        score = weight + 0.4 * KIND_PRIORITY.get(kind, 0.3)
        if kind in covered:
            score -= 0.25
        # A question whose words all appear in the answer has probably been answered.
        words = _tokens(text)
        if words and len(words & _tokens(answer)) / len(words) > 0.85:
            score -= 0.35
        pool.append({"q": text, "kind": kind, "score": score})

    chosen = []
    while pool and len(chosen) < limit:
        for item in pool:
            repeat = max((similarity(item["q"], c["q"], shared) for c in chosen), default=0)
            same_kind = any(item["kind"] == c["kind"] for c in chosen)
            item["value"] = item["score"] - 0.8 * repeat - (0.3 if same_kind else 0)
        best = max(pool, key=lambda i: i["value"])
        pool.remove(best)
        if all(similarity(best["q"], c["q"], shared) < SIMILAR for c in chosen):
            chosen.append(best)
    return [{"q": c["q"], "kind": c["kind"]} for c in chosen]


def openers(recent_questions, limit=6, mode="all"):
    """Openers for an empty chat, as [{"q", "topic", "label", "reason"}].

    With no history these are common problems from different areas. With history,
    half continue what the person was dealing with and half stay general, so one
    old question does not take over the page. A mode keeps all of it to that
    mode's problems.
    """
    def fits(topic_id):
        return mode == "all" or retrieval.mode_of_topic(topic_id) == mode

    recent = [q for q in recent_questions if isinstance(q, str) and q.strip()][:20]
    seen_topics = []
    for question in recent:
        for topic_id in retrieval.detect_topics(question, limit=1):
            if topic_id not in seen_topics and fits(topic_id):
                seen_topics.append(topic_id)

    picks = []

    def add(q, topic_id, reason):
        shared = _topic_words([topic_id])
        fresh = not any(similarity(q, old, shared) >= SIMILAR for old in recent)
        if len(picks) < limit and fresh and all(similarity(q, p["q"], shared) < SIMILAR for p in picks):
            picks.append({"q": q, "topic": topic_id, "label": TOPICS[topic_id]["label"], "reason": reason})
            return True
        return False

    for topic_id in seen_topics[:2]:
        topic = TOPICS[topic_id]
        covered = {kind_of(q) for q in recent if topic_id in retrieval.detect_topics(q)}
        options = sorted(topic["follow_ups"], key=lambda f: (f["kind"] in covered, -KIND_PRIORITY.get(f["kind"], 0)))
        for option in options[:2 if topic_id == seen_topics[0] else 1]:
            add(option["q"], topic_id, "continue")
    for topic_id in seen_topics[:2]:
        for related in TOPICS[topic_id]["related"]:
            if related not in seen_topics and fits(related) and add(TOPICS[related]["starter"], related, "related"):
                break
    for topic_id in retrieval.MODES[mode]["defaults"] + list(TOPICS):
        if len(picks) >= limit:
            break
        if fits(topic_id) and topic_id not in seen_topics and all(p["topic"] != topic_id for p in picks):
            add(TOPICS[topic_id]["starter"], topic_id, "common")
    return picks


# ---------------------------------------------------------------------------
# Who to call
# ---------------------------------------------------------------------------
_DANGER = re.compile(
    r"\b(?:is|are|keeps?|started) (?:beating|hitting|attacking|hurting)|\bgoing to kill\b|threaten\w* to kill|\bkill me\b|right now.{0,40}(?:violent|danger|attack)|"
    r"\b(?:unsafe|in danger|bleeding|being followed)\b|locked me",
    re.I,
)
_SELF_HARM = re.compile(r"\b(?:kill myself|end my life|ending my life|want to die|suicidal|commit suicide|take my own life)\b|आत्महत्या|मर जाना", re.I)


# Topics where someone may be hurt or hunted, so 112 is worth showing.
_EMERGENCY_TOPICS = {"domestic_violence", "threats", "accident", "juvenile", "witness", "violent_crime", "sexual_offence"}
_WANTS_NUMBER = re.compile(
    r"\b(?:phone|helplines?|help\s?lines?|toll.?free|hotline)\b|\bcontact (?:number|details)\b|\bnumbers? (?:to|for|i can|can i)\b|\bwhom? (?:do|should|can|to) (?:i )?(?:call|contact)\b", re.I
)


def help_for(question, topics):
    """Phone numbers and portals worth showing with this answer, most urgent first."""
    keys = []
    asked = bool(_WANTS_NUMBER.search(question))
    if _SELF_HARM.search(question):
        keys += ["mental_health", "emergency"]
    if _DANGER.search(question):
        keys.append("emergency")
    for topic_id in topics[:1]:
        keys += [k for k in TOPICS[topic_id]["help"] if k != "emergency" or asked or topic_id in _EMERGENCY_TOPICS]
    if asked:
        keys += ["emergency", "legal_aid"]
    unique = list(dict.fromkeys(keys))[:3]
    return [{"id": k, **HELP[k]} for k in unique]


def is_urgent(question):
    return bool(_DANGER.search(question) or _SELF_HARM.search(question))
