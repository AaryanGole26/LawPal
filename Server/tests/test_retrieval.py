import json
import time

import pytest

import retrieval
from corpus import export, refresh
from evals import run as evals


@pytest.mark.parametrize(
    "text,expected",
    [
        ("section 138 of the NI Act", [("NIA", "138")]),
        ("IPC 302", [("IPC", "302")]),
        ("u/s 498A", [("IPC", "498A")]),
        ("Article 21", [("COI", "21")]),
        ("धारा 420", [("IPC", "420")]),
        ("BNS 318(4)", [("BNS", "318")]),
        ("sec 65B evidence act", [("IEA", "65B")]),
        ("is 377 still a crime", [("IPC", "377")]),
        ("section 144", [("CRPC", "144")]),
        ("I paid 420 rupees", []),
        ("I paid Rs 500 for a case", []),
        ("a refund of 302 dollars", []),
    ],
)
def test_parse_references(text, expected):
    assert retrieval.parse_references(text) == expected


def test_every_anchor_gloss_and_update_points_at_real_law():
    for topic in retrieval.TOPICS.values():
        assert set(topic["related"]) <= set(retrieval.TOPICS), topic["id"]
        assert set(topic["help"]) <= set(retrieval.HELP), topic["id"]
        for anchor in topic["anchors"]:
            row = retrieval.library.section(*anchor.split(":"))
            assert row and not row["state"], f"{topic['id']}: {anchor}"
    for ref in retrieval.PLAIN:
        assert retrieval.library.section(*ref.split(":")), ref
    for update in retrieval.UPDATES:
        for affected in update["affects"]:
            assert affected["act"] in retrieval.CATALOGUE
            for number in affected.get("sections", []):
                assert retrieval.library.section(affected["act"], number), (update["id"], number)


def test_every_replacement_section_exists():
    for old, table in retrieval.OLD_NEW.items():
        for number, entry in table["sections"].items():
            for item in entry["to"]:
                assert retrieval.library.section(table["new"], item["s"]), (old, number, item)


def test_well_known_conversions():
    pairs = {("IPC", "302"): "103", ("IPC", "420"): "318", ("IPC", "498A"): "85", ("CRPC", "154"): "173", ("CRPC", "438"): "482", ("IEA", "65B"): "63"}
    for (act, number), new in pairs.items():
        assert retrieval.successors(act, number)[0][1] == new


def test_fired_is_not_an_fir():
    assert "fir" not in retrieval.detect_topics("I was fired")
    assert "termination" in retrieval.detect_topics("I was fired")


def test_every_suggestion_knows_its_own_topic():
    for topic in retrieval.TOPICS.values():
        for question in [topic["starter"], *(f["q"] for f in topic["follow_ups"])]:
            assert retrieval.detect_topics(question) == [topic["id"]]


def test_words_inside_a_signal_are_allowed():
    assert retrieval.detect_topics("the cheque he gave me bounced")[0] == "cheque"


def test_a_vague_question_is_read_with_what_came_before():
    alone = retrieval.search("which court do I go to?")
    together = retrieval.search("which court do I go to?", earlier=["My cheque bounced last week"])
    assert alone["topics"] == []
    assert "NIA" in {s["act"] for s in together["sections"][:3]}
    changed = retrieval.search("my landlord wants me out", earlier=["My cheque bounced last week"])
    assert "NIA" not in {s["act"] for s in changed["sections"]}


def test_repealed_law_is_not_offered_unasked():
    sections = retrieval.search("punishment for murder")["sections"]
    assert sections[0]["act"] == "BNS"
    assert all(s["status"] != "repealed" for s in sections[:3])


def test_personal_law_follows_the_community_named():
    acts = {s["act"] for s in retrieval.search("muslim woman maintenance after divorce")["sections"]}
    assert not acts & {"HMA", "HSA", "HAMA"}


def test_long_sections_are_trimmed_to_the_relevant_part():
    section = retrieval.describe(retrieval.library.section("CPA", "2"), "what is deficiency in service")
    assert section["trimmed"] and len(section["text"]) < 4000
    assert "deficiency" in section["text"]


def test_vector_outage_or_slowness_never_stalls_search(monkeypatch):
    index = retrieval.VectorIndex(api_key="x")
    monkeypatch.setattr(index, "_query", lambda *a: time.sleep(5))
    monkeypatch.setattr(retrieval, "VECTOR_TIMEOUT_SECONDS", 0.1)
    monkeypatch.setattr(retrieval, "vectors", index)
    started = time.monotonic()
    assert retrieval.search("my cheque bounced")["sections"]
    assert time.monotonic() - started < 2

    def boom(*a):
        raise RuntimeError("down")

    monkeypatch.setattr(index, "_query", boom)
    assert retrieval.search("my cheque bounced")["sections"]


def test_vector_results_can_add_sections(monkeypatch):
    index = retrieval.VectorIndex(api_key="x")
    monkeypatch.setattr(index, "_query", lambda *a: [[("BNS", "303"), ("NOPE", "1")]])
    monkeypatch.setattr(retrieval, "vectors", index)
    assert ("BNS", "303") in [(s["act"], s["n"]) for s in retrieval.search("zzz unknown words")["sections"]]


def test_retrieval_quality_does_not_regress():
    cases = evals.load()
    for split, floor in (("dev", 0.95), ("test", 0.95), ("hard", 0.7)):
        result, misses = evals.score([c for c in cases if c["split"] == split])
        assert result["hit@6"] >= floor, [m[0]["q"] for m in misses]


# --- corpus refresh ----------------------------------------------------------------
def _act(texts, **extra):
    return {"code": "X", "name": "X Act", "sections": [{"n": n, "title": "T", "text": t, **extra} for n, t in texts.items()]}


def test_refresh_reports_an_amendment():
    problems, changes = refresh.compare(_act({"1": "old text here"}), _act({"1": "new text here"}))
    assert problems == [] and "section 1" in changes[0]


def test_refresh_stops_when_law_goes_missing():
    old = _act({str(i): "x" * 500 for i in range(50)})
    assert refresh.compare(old, _act({str(i): "x" * 500 for i in range(30)}))[0]
    assert refresh.compare(old, _act({str(i): ("x" * 500 if i else "x" * 100) for i in range(50)}))[0]


def test_cleaning_removes_headings_and_footnote_marks():
    raw = 'CHAPTER X \nOFFENCES \n59. Punishment for theft .—(1) Whoever takes \n( 2) 1[any property] shall sub -section \npay.'
    assert refresh.clean_text(raw, "59", "Punishment for theft") == "(1) Whoever takes\n(2) any property shall sub-section pay."


def test_corpus_files_are_one_section_per_line():
    text = (refresh.ACTS_DIR / "BNS.json").read_text(encoding="utf-8")
    act = json.loads(text)
    assert refresh.dump_act(act) == text


def test_website_data_matches_the_corpus():
    for name, payload in export.build().items():
        assert (export.TARGET / name).read_text(encoding="utf-8") == export.dump(payload), "run python corpus/export.py"
