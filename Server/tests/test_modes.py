"""The kinds of chat: each leans search, openers and advice without shutting anything out."""
import pytest

import app as app_module
import recommend
import retrieval
from conftest import chat
from evals import run as evals

MODES = [m for m in retrieval.MODES if m != "all"]


def test_every_topic_group_belongs_to_one_mode():
    for topic in retrieval.TOPICS.values():
        assert sum(topic["group"] in m["groups"] for m in retrieval.MODES.values()) == 1, topic["id"]
    for mode in retrieval.MODES.values():
        assert set(mode["acts"]) <= set(retrieval.CATALOGUE)
        assert set(mode["defaults"]) <= set(retrieval.TOPICS)


@pytest.mark.parametrize("mode", MODES)
def test_openers_stay_within_the_mode(mode):
    picks = recommend.openers(["My husband hits me", "My cheque bounced", "Police will not take my FIR"], mode=mode)
    assert len(picks) == 6
    assert {retrieval.mode_of_topic(p["topic"]) for p in picks} == {mode}
    assert any(p["reason"] == "continue" for p in picks)


def test_general_openers_cover_different_modes():
    assert len({retrieval.mode_of_topic(p["topic"]) for p in recommend.openers([])}) == 3


def test_mode_settles_an_ambiguous_question():
    def acts(mode):
        return {s["act"] for s in retrieval.search("How do I file a complaint and which court hears it?", mode=mode)["sections"][:4]}

    assert acts("criminal") & set(retrieval.MODES["criminal"]["acts"])
    assert acts("business") != acts("criminal")


@pytest.mark.parametrize("mode", MODES)
def test_a_mode_never_makes_search_worse_much(mode):
    """Asking in any chat, even the wrong one, still finds the right law."""
    cases = [c for c in evals.load() if c["split"] in ("dev", "test")]
    result, _ = evals.score(cases, lambda q, limit: retrieval.search(q, limit=limit, mode=mode))
    assert result["hit@6"] >= 0.95


def test_the_model_is_told_which_chat_it_is(client, groq):
    chat(client, "Can I get bail?", mode="criminal", stream=True).get_data()
    system = [c for c in groq.calls if c.get("stream")][-1]["messages"][0]["content"]
    assert "police, crime and rights chat" in system
    assert "Police, crime and rights" in groq.planner_calls[0]["messages"][-1]["content"]


@pytest.mark.parametrize("mode", [None, "nonsense", 7, ["family"], "all"])
def test_unknown_modes_mean_the_general_chat(client, groq, mode):
    response = chat(client, "Can I get bail?", mode=mode)
    assert response.status_code == 200
    assert "The user chose" not in groq.calls[-1]["messages"][0]["content"]
    assert response.json["betterMode"] is None


def test_wrong_chat_still_answers_and_points_to_the_right_one(client, groq):
    body = chat(client, "My cheque bounced, what can I do?", mode="family").json
    assert body["sources"][0]["act"] == "NIA"
    assert body["betterMode"] == {"id": "business", "label": "Business, work and consumer"}
    assert chat(client, "My cheque bounced, what can I do?", mode="business").json["betterMode"] is None


def test_suggestions_take_a_mode(client):
    picks = client.post("/suggestions", json={"recent": [], "mode": "family"}).json["suggestions"]
    assert {retrieval.mode_of_topic(p["topic"]) for p in picks} == {"family"}
