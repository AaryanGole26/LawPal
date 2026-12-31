"""Conversations stay conversations, and someone in trouble is never brushed off."""
from types import SimpleNamespace as N

import pytest

import app as app_module
import llm
import recommend
import retrieval
import updater
from conftest import chat

CRIME = "I witnessed a kidnapping, rape and murder, what do I do??"
HISTORY = [{"role": "user", "content": CRIME}, {"role": "bot", "content": "Report it to the police at once."}]


def system(groq):
    return groq.calls[-1]["messages"][0]["content"]


@pytest.mark.parametrize("kind", ["other", "smalltalk", "legal"])
def test_a_witness_gets_the_law_whatever_the_planner_says(client, groq, kind):
    groq.plan = {"kind": kind}
    groq.answer = "Call 112. You must report it [1]."
    body = chat(client, CRIME).json
    assert ("BNSS", "33") in {(s["act"], s["n"]) for s in body["sources"]}
    assert ("BNSS", "173") in {(s["act"], s["n"]) for s in body["sources"]}
    assert body["help"][0]["phone"] == "112"
    assert body["followUps"]


@pytest.mark.parametrize("kind", ["other", "smalltalk", "legal"])
def test_any_phone_number_is_about_what_came_before(client, groq, kind):
    groq.plan = {"kind": kind}
    body = chat(client, "any phone number?", history=HISTORY).json
    sent = groq.calls[-1]["messages"]
    assert [m["content"] for m in sent[1:3]] == [m["content"] for m in HISTORY]
    assert "112" in sent[-1]["content"] and "15100" in sent[-1]["content"]
    assert {h["phone"] for h in body["help"]} == {"112", "15100"}
    assert body["topics"][0]["id"] == "witness"


def test_thanks_is_a_chat_that_remembers(client, groq):
    groq.plan = {"kind": "smalltalk"}
    body = chat(client, "ok thank you so much!", history=HISTORY).json
    assert body["sources"] == []
    assert [m["content"] for m in groq.calls[-1]["messages"][1:]] == [CRIME, HISTORY[1]["content"], "ok thank you so much!"]


def test_something_unrelated_shows_no_law(client, groq):
    groq.plan, groq.answer = {"kind": "other"}, "I only cover Indian law."
    assert chat(client, "write a poem about cats").json["sources"] == []
    assert chat(client, "write a poem about cats", history=HISTORY).json["sources"] == []


@pytest.mark.parametrize("question, first", [
    ("I saw someone get stabbed", "witness"), ("my friend was murdered", "violent_crime"), ("someone kidnapped my daughter", "violent_crime"),
    ("my brother has gone missing", "violent_crime"), ("I was raped", "sexual_offence"), ("a man molested my sister", "sexual_offence"),
])
def test_serious_crimes_are_recognised(question, first):
    found = retrieval.search(question)
    assert found["topics"][0] == first
    assert "BNSS:173" in [f"{s['act']}:{s['n']}" for s in found["sections"]]
    assert recommend.help_for(question, found["topics"])[0]["phone"] == "112"


def test_a_will_that_needs_witnesses_is_not_a_crime():
    assert "witness" not in retrieval.detect_topics("does my will need to be witnessed by two people?")


def test_the_latest_subject_wins():
    found = retrieval.search("which court?", earlier=[CRIME, "ok now my cheque bounced", "hmm"])
    assert found["topics"][0] == "cheque"


# ---------------------------------------------------------------------------
# Vectors
# ---------------------------------------------------------------------------
class TooMany(Exception):
    status = 429


@pytest.fixture
def pinecone(monkeypatch, tmp_path):
    for module in (retrieval, updater):
        monkeypatch.setattr(module, "DATA_DIR", tmp_path)
    fake = retrieval.VectorIndex(api_key="k")
    fake.ready, fake.synced = False, 0

    def sync(library):
        fake.synced += 1

    fake.sync = sync
    monkeypatch.setattr(retrieval, "vectors", fake)
    monkeypatch.setattr(retrieval, "EMBED_WAIT_SECONDS", 0)
    return fake


def test_pinecone_fills_itself_once_and_is_used_only_when_complete(pinecone, monkeypatch):
    monkeypatch.setattr(pinecone, "_query", lambda texts, limit: [[("RTI", "7")] for _ in texts])
    assert pinecone.query(["x"]) == []
    assert updater.check_vectors() is True
    retrieval.load()
    assert pinecone.query(["x", "y"]) == [[("RTI", "7")], [("RTI", "7")]]
    assert updater.check_vectors() is False
    assert pinecone.synced == 1
    assert updater.summary()["vectorsReady"] is True


def test_an_unfinished_upload_is_not_used(pinecone):
    pinecone.sync = lambda library: 1 / 0
    with pytest.raises(ZeroDivisionError):
        updater.check_vectors()
    retrieval.load()
    assert pinecone.ready is False


def test_the_free_plans_rate_limit_is_waited_out(pinecone, monkeypatch):
    replies = [TooMany(), TooMany(), [[0.1]]]

    def embed(texts, input_type):
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(pinecone, "_embed", embed)
    assert pinecone._embed_patiently(["x"]) == [[0.1]]


def test_a_new_key_does_not_wait_until_tomorrow(pinecone, monkeypatch):
    monkeypatch.setattr(updater, "UPDATE_HOURS", 24)
    updater.save_status(ran=updater._now(), base=retrieval.BASE)
    assert updater._seconds_until_due() == 0
    updater.save_status(vectors_tried=updater._now())
    assert updater._seconds_until_due() == 0  # Cut short by a deploy: carry on.
    updater.save_status(errors={"vectors": "RateLimitError"})
    assert updater._seconds_until_due() > 3600  # Failed: wait for the quota.
    updater.save_status(errors={}, vectors="done")
    assert updater._seconds_until_due() > 3600


def test_a_lock_left_by_a_stopped_server_is_taken_over(pinecone):
    import os
    import time

    with updater._Lock() as mine:
        assert mine
        with updater._Lock() as second:
            assert not second
    path = retrieval.DATA_DIR / "update.lock"
    path.touch()
    os.utime(path, (time.time() - updater.LOCK_STALE_SECONDS - 5,) * 2)
    with updater._Lock() as mine:
        assert mine


def test_pinecone_changes_what_is_found(pinecone, monkeypatch):
    """Meaning finds what words cannot, for the question itself and each restatement."""
    asked = []

    def query(texts, limit):
        asked.extend(texts)
        return [[("TPA", "108"), ("TPA", "106")] for _ in texts]

    monkeypatch.setattr(pinecone, "_query", query)
    question = "मकान मालिक पैसे वापस नहीं दे रहा"
    assert not retrieval.search(question)["sections"]
    pinecone.ready = True
    assert [(s["act"], s["n"]) for s in retrieval.search(question)["sections"]] == [("TPA", "108"), ("TPA", "106")]
    retrieval.search(question, ["refund of security deposit by lessor"])
    assert asked[-2:] == [question, "refund of security deposit by lessor"]


def test_search_survives_pinecone_failing(pinecone, monkeypatch):
    pinecone.ready = True
    monkeypatch.setattr(pinecone, "_query", lambda *_: 1 / 0)
    assert retrieval.search("my cheque bounced")["sections"][0]["act"] == "NIA"


# ---------------------------------------------------------------------------
# Never make up the law
# ---------------------------------------------------------------------------
HINDI = "मेरा मकान मालिक डिपॉजिट वापस नहीं कर रहा, क्या करूँ?"
INVENTED = "Send a notice and wait 30 days. Then go to the consumer commission, where the fee is 100 rupees. " * 5


def test_a_broken_plan_is_asked_for_again(client, groq, monkeypatch):
    replies = ['{"kind": "legal", "queries" ["deposit"]}', '{"kind": "legal", "queries": ["refund of security deposit by lessor"]}']
    asked, create = [], groq._create

    def flaky(**kwargs):
        if kwargs.get("stream"):
            return create(**kwargs)
        asked.append(kwargs)
        return N(choices=[N(message=N(content=replies[len(asked) - 1]))])

    groq.chat.completions.create = flaky
    body = chat(client, HINDI).json
    assert len(asked) == 2 and "response_format" in asked[0] and "response_format" not in asked[1]
    assert body["sources"]


def test_a_long_answer_without_law_is_flagged(client, groq):
    groq.plan, groq.answer = "not json", INVENTED
    body = chat(client, HINDI).json
    assert body["sources"] == []
    assert "does not cite any law" in body["notice"]
    assert "Give no steps" in system(groq) and "Nothing relevant was found" in groq.prompt


def test_short_or_cited_answers_are_not_flagged(client, groq):
    groq.answer = "Call 112 now, or 15100 for free legal aid."
    assert chat(client, "any phone number?", history=HISTORY).json["notice"] is None
    groq.answer = INVENTED + "[1]"
    assert chat(client, "my cheque bounced").json["notice"] is None


def test_a_bare_section_number_means_the_source(client, groq):
    groq.answer = "The officer must record it, as section 173 requires [1]. Section 154 of the CrPC said the same."
    also = chat(client, CRIME).json["alsoMentioned"]
    assert [(a["act"], a["n"]) for a in also] == [("CRPC", "154")]


def test_suggestions_stay_in_the_language_of_the_question():
    picks = recommend.follow_ups(CRIME, "Report it.", [], ["witness"], ["क्या मुझे लिखित बयान देना ज़रूरी है?", "Can I stay anonymous as a witness?"])
    assert all(recommend.is_english(p["q"]) for p in picks)
    assert recommend.follow_ups(HINDI, "जवाब", [], [], ["क्या मुझे नोटिस भेजना चाहिए?"])


@pytest.mark.parametrize("question, english, invented", [
    (HINDI, "My landlord is not returning my deposit, what should I do?", "section 72 of the BNS refund of deposit"),
    ("माझ्या घरमालकाने डिपॉझिट परत दिले नाही", "My landlord did not return my deposit", "section 9 of the Hindu Marriage Act restitution"),
])
def test_an_invented_section_number_cannot_steer_the_search(client, groq, question, english, invented):
    """Seen live: the planner named BNS 72 for a rent deposit, and that decided everything."""
    groq.plan = {"english": english, "queries": [invented]}
    body = chat(client, question, mode="family").json
    assert body["topics"][0]["id"] == "tenancy"
    assert body["sources"][0]["act"] == "TPA"
    assert body["betterMode"] is None


@pytest.mark.parametrize("question", ["धारा 420 क्या है?", "धारा ४२० क्या है?"])
def test_a_section_the_person_wrote_still_leads(client, groq, question):
    groq.plan = {"english": "What is section 420?"}
    assert (lambda s: (s["act"], s["n"]))(chat(client, question).json["sources"][0]) == ("BNS", "318")


def test_indian_languages_are_planned_by_the_large_model(client, groq):
    chat(client, HINDI)
    chat(client, "my landlord kept my deposit")
    assert [c["model"] for c in groq.planner_calls] == [llm.ANSWER_MODEL, llm.PLANNER_MODEL]


def test_a_figure_the_law_does_not_give_is_flagged(client, groq):
    """Seen live: "RBI repo rate + 2%" for a rent deposit."""
    groq.plan = {"english": "My landlord did not return my deposit"}
    groq.answer = "15 दिवसांत नोटीस द्या [1]. व्याज 2% मागा."
    notice = chat(client, "माझ्या घरमालकाने डिपॉझिट परत दिले नाही").json["notice"]
    assert "2%" in notice and "15" not in notice
    assert "not about claiming a deposit" in groq.prompt


@pytest.mark.parametrize("answer, missing", [
    ("Within 30 days, then 15 days, or 6 months.", []), ("Paid by the 7 day limit", []), ("Wait 45 days.", ["45 days"]), ("Interest at 18% a year.", ["18%"]),
    ("Up to 3 years.", []), ("Section 138 and Rs 500.", []), ("Within 12 months.", []), ("30‑दिन के भीतर", []), ("90 दिन के भीतर", ["90 दिन"]),
])
def test_figures_are_looked_up_in_words_too(answer, missing):
    law = "within thirty days; fifteen days' notice; six months; before the seventh day; three years; one year"
    assert llm.unsupported_figures(answer, law) == missing


def test_named_sections_get_their_marks(client, groq):
    sections = [{"act": "COW", "n": "17"}, {"act": "COW", "n": "45"}]
    text = "Wages are due by the 7th day (section 17 (1)(iv)). File under section 45 of the Code on Wages."
    assert llm.add_missing_citations(text, sections) == (
        "Wages are due by the 7th day (section 17 (1)(iv) [1]). File under section 45 [2] of the Code on Wages."
    )
    groq.answer = text + " Keep your payslips." * 20
    body = chat(client, "mera boss salary nahi de raha").json
    assert body["cited"] and "does not cite any law" not in (body["notice"] or "")


def test_marks_are_not_added_for_another_act():
    sections = [{"act": "COW", "n": "45"}]
    assert "[1]" not in llm.add_missing_citations("Apply under section 45 of the BNSS.", sections)
    assert llm.add_missing_citations("Already marked [1], section 45.", sections).count("[1]") == 1
