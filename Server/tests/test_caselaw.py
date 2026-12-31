from types import SimpleNamespace

import pytest

import app as app_module
import caselaw
from caselaw import CaseLawClient, CaseLawError
from conftest import auth, chat

PAYLOAD = {
    "found": "1 - 10 of 99",
    "docs": [
        {"tid": 123, "title": "Asha <b>Traders</b> vs Ravi", "docsource": "Supreme Court of India", "publishdate": "2026-02-01", "headline": "the <b>cheque</b> was dishonoured ."},
        {"tid": "javascript:alert(1)", "title": "bad id"},
        "junk",
    ],
}


@pytest.fixture
def kanoon(monkeypatch, ecourts_ready):
    calls = []

    def fake_post(url, params, headers, timeout):
        calls.append({"url": url, "params": params, "headers": headers})
        return fake_post.response

    fake_post.response = SimpleNamespace(ok=True, status_code=200, json=lambda: PAYLOAD)
    monkeypatch.setattr(caselaw.requests, "post", fake_post)
    monkeypatch.setattr(app_module, "caselaw_client", CaseLawClient(token="t"))
    return SimpleNamespace(calls=calls, post=fake_post, budget=ecourts_ready)


def test_results_are_cleaned():
    (result,) = caselaw.normalise(PAYLOAD, 5)
    assert result["title"] == "Asha Traders vs Ravi"
    assert result["excerpt"] == "the cheque was dishonoured."
    assert result["url"] == "https://indiankanoon.org/doc/123/"
    assert caselaw.normalise(None, 5) == caselaw.normalise({"docs": None}, 5) == []


def test_signed_in_user_asking_for_case_law_gets_it(client, groq, kanoon):
    groq.plan = {"judgments": "cheque dishonour security doctypes: laws"}
    body = chat(client, "recent judgments on cheque bounce?", auth()).get_json()
    assert body["judgments"][0]["court"] == "Supreme Court of India"
    assert "Asha Traders vs Ravi" in groq.prompt and "not full rulings" in groq.prompt
    assert kanoon.calls[0]["params"]["formInput"].count("doctypes:") == 1, "filters cannot be injected"
    assert kanoon.budget.store.spent_today() == caselaw.SEARCH_COST


def test_repeat_search_is_free(client, groq, kanoon):
    groq.plan = {"judgments": "cheque dishonour"}
    chat(client, "judgments on cheque bounce?", auth())
    chat(client, "judgments on cheque bounce?", auth())
    assert len(kanoon.calls) == 1


def test_guest_and_ordinary_questions_spend_nothing(client, groq, kanoon):
    chat(client, "my cheque bounced", auth())
    groq.plan = {"judgments": "cheque dishonour"}
    body = chat(client, "judgments on cheque bounce?").get_json()
    assert kanoon.calls == [] and "Log in" in body["notice"]


def test_failure_is_refunded_and_chat_continues(client, groq, kanoon):
    kanoon.post.response = SimpleNamespace(ok=False, status_code=403, json=lambda: {})
    groq.plan = {"judgments": "cheque dishonour"}
    body = chat(client, "judgments on cheque bounce?", auth()).get_json()
    assert body["judgments"] == [] and "statutes alone" in body["notice"]
    assert kanoon.budget.store.spent_today() == 0
    with pytest.raises(CaseLawError):
        app_module.caselaw_client.search("x", kanoon.budget, "user:a")


def test_shared_daily_cap(client, groq, kanoon):
    kanoon.budget.user_daily_limit = 0
    groq.plan = {"judgments": "cheque dishonour"}
    body = chat(client, "judgments on cheque bounce?", auth()).get_json()
    assert kanoon.calls == [] and "daily limit" in body["notice"]
