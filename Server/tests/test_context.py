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
    assert updater._seconds_until_due() > 3600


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
