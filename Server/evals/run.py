"""Score retrieval on evals/retrieval.jsonl.

    python evals/run.py            # summary
    python evals/run.py --misses   # and list the questions that failed
    python evals/run.py --compare  # keywords, Pinecone and both, side by side

A question is a hit at k if any acceptable section is in the first k results.
Tune against "dev" only. "test" is its held-out half. "hard" is story-like phrasing that
search alone handles poorly; the planner in llm.py exists to close that gap, and this
script does not call it.
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import retrieval  # noqa: E402


def load():
    lines = (Path(__file__).resolve().parent / "retrieval.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def score(cases, search=retrieval.search):
    at1 = at6 = reciprocal = 0
    misses = []
    for case in cases:
        got = [f"{s['act']}:{s['n']}" for s in search(case["q"], limit=6)["sections"]]
        rank = next((i for i, ref in enumerate(got) if ref in case["any"]), None)
        if rank is None:
            misses.append((case, got))
            continue
        at6 += 1
        at1 += rank == 0
        reciprocal += 1 / (rank + 1)
    n = len(cases)
    return {"n": n, "hit@1": at1 / n, "hit@6": at6 / n, "mrr": reciprocal / n}, misses


def by_vector_alone(question, limit):
    """Pinecone's own ranking, with no topics, keywords or section numbers."""
    refs = (retrieval.vectors.query([question]) or [[]])[0]
    return {"sections": [{"act": act, "n": number} for act, number in refs[:limit]]}


def patient_query(texts, limit=20):
    """Pinecone without the time limit chats have. A missed reply would count as a
    wrong answer, so this tries again and then stops, rather than score a guess."""
    if not retrieval.vectors.ready:
        return []
    key = (tuple(texts), limit)
    for attempt in range(4):
        if key in _answered:
            break
        try:
            _answered[key] = retrieval.vectors._query(list(texts), limit)
        except Exception as exc:
            if attempt == 3:
                sys.exit(f"Pinecone did not answer: {type(exc).__name__}: {str(exc)[:300]}")
            time.sleep(5 * (attempt + 1))
    return _answered[key]


_answered = {}


def compare():
    """The same questions three ways. Needs PINECONE_API and a finished index."""
    retrieval.vectors.read_env()
    if not retrieval.vectors.configured:
        sys.exit("PINECONE_API is not set.")
    retrieval.vectors.ready = True
    retrieval.vectors.query = patient_query
    print("Connecting to Pinecone...", file=sys.stderr, flush=True)
    if not patient_query(["cheque bounced"])[0]:
        sys.exit("The Pinecone index is empty. Fill it first: python retrieval.py embed")
    print("Connected. This takes a few minutes.", file=sys.stderr, flush=True)

    def without_vectors(question, limit):
        retrieval.vectors.ready = False
        try:
            return retrieval.search(question, limit=limit)
        finally:
            retrieval.vectors.ready = True

    print("| Questions | Method | Hit@1 | Hit@6 | MRR |\n|---|---|---|---|---|")
    for split in ("dev", "test", "hard"):
        cases = [c for c in load() if c["split"] == split]
        for name, search in (("Keywords and topics", without_vectors), ("Pinecone alone", by_vector_alone), ("Both (LawPal)", retrieval.search)):
            result, _ = score(cases, search)
            print(f"| {split} ({result['n']}) | {name} | {result['hit@1']:.0%} | {result['hit@6']:.0%} | {result['mrr']:.2f} |", flush=True)


if __name__ == "__main__":
    if "--compare" in sys.argv:
        compare()
        sys.exit()
    for split in ("dev", "test", "hard"):
        result, missed = score([c for c in load() if c["split"] == split])
        print(f"{split:5} n={result['n']}  hit@1 {result['hit@1']:.0%}  hit@6 {result['hit@6']:.0%}  MRR {result['mrr']:.2f}")
        if "--misses" in sys.argv:
            for case, got in missed:
                print(f"   {case['q']}\n      wanted {' '.join(case['any'])}, got {' '.join(got)}")
