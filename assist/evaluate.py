"""E2: evaluation on 40 questions. Prints one table, pilot vs. prototype.

Metric definitions (also in the note, C3):
  recall@5            answerable qs: |relevant docs in top-5| / |relevant docs|
  MRR                 answerable qs: 1 / rank of first relevant doc (0 if none in top 10)
  citation precision  answered qs:   cited docs that are relevant / all cited docs
  numeric faithfulness answered qs:  share of answers where every number in every
                      sentence appears in a chunk that sentence cites
  refusal accuracy    all qs:        refused iff unanswerable
  answer accuracy     answerable qs: answered and every expected figure present
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import numbers
from .answer import Answer, answer, naive_answer
from .index import Index

QUESTIONS = Path(__file__).resolve().parent.parent / "data" / "eval_questions.jsonl"


@dataclass
class Row:
    q: dict
    a: Answer
    top5: list[str]
    rank: int | None


def load_questions(path: Path = QUESTIONS) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def _faithful(a: Answer, index: Index) -> bool:
    for sent, cites in a.sentences:
        texts = [index.chunk_by_id[c].text for c in cites if c in index.chunk_by_id]
        if numbers.check_sentence(sent, texts):
            return False
    return True


def run(index: Index, fn: Callable[[str, Index], Answer], qs: list[dict]) -> list[Row]:
    rows = []
    for q in qs:
        a = fn(q["q"], index)
        docs = index.top_docs(a.hits, k=10)
        rank = next((i for i, d in enumerate(docs, start=1) if d in q["relevant"]), None)
        rows.append(Row(q, a, docs[:5], rank))
    return rows


def metrics(rows: list[Row], index: Index) -> dict[str, float]:
    ans = [r for r in rows if r.q["answerable"]]
    rec = [len(set(r.top5) & set(r.q["relevant"])) / len(r.q["relevant"]) for r in ans]
    mrr = [1 / r.rank if r.rank else 0.0 for r in ans]
    answered = [r for r in rows if not r.a.refused]
    cited = [(d, d in r.q["relevant"]) for r in answered for d in r.a.cited_docs]
    correct_refusal = [r.a.refused != r.q["answerable"] for r in rows]

    def acc(r: Row) -> bool:
        if r.a.refused:
            return False
        got = numbers.values(r.a.text)
        return all(v in got for e in r.q["expect"] for v in numbers.values(e))
    return {
        "recall@5": sum(rec) / len(rec),
        "MRR": sum(mrr) / len(mrr),
        "citation precision": (sum(ok for _, ok in cited) / len(cited)) if cited else 0.0,
        "numeric faithfulness": (sum(_faithful(r.a, index) for r in answered) / len(answered)) if answered else 1.0,
        "refusal accuracy": sum(correct_refusal) / len(rows),
        "answer accuracy": sum(acc(r) for r in ans) / len(ans),
    }


def by_language(rows: list[Row]) -> dict[str, float]:
    out: dict[str, list[float]] = {}
    for r in rows:
        if r.q["answerable"]:
            out.setdefault(r.q["lang"], []).append(
                len(set(r.top5) & set(r.q["relevant"])) / len(r.q["relevant"]))
    return {k: sum(v) / len(v) for k, v in sorted(out.items())}


def report(index: Index | None = None) -> dict:
    index = index or Index()
    qs = load_questions()
    pilot = run(index, naive_answer, qs)
    ours = run(index, answer, qs)
    m_p, m_o = metrics(pilot, index), metrics(ours, index)
    failures = []
    for r in ours:
        ok_refusal = r.a.refused != r.q["answerable"]
        got = numbers.values(r.a.text)
        ok_answer = (not r.q["answerable"]) or (not r.a.refused and all(
            v in got for e in r.q["expect"] for v in numbers.values(e)))
        if not (ok_refusal and ok_answer):
            failures.append({"id": r.q["id"], "q": r.q["q"], "answer": r.a.text,
                             "reason": r.a.reason, "note": r.q.get("note", "")})
    return {
        "n": len(qs), "answerable": sum(q["answerable"] for q in qs),
        "roman_hi_bn": sum(q["lang"] != "en" for q in qs),
        "pilot": m_p, "prototype": m_o,
        "recall_by_language": {"pilot": by_language(pilot), "prototype": by_language(ours)},
        "failures": failures,
        "rows": [{"id": r.q["id"], "lang": r.q["lang"], "q": r.q["q"], "answerable": r.q["answerable"],
                  "refused": r.a.refused, "answer": r.a.text, "citations": r.a.cited_docs,
                  "top5": r.top5, "pilot_answer": p.a.text, "reason": r.a.reason}
                 for r, p in zip(ours, pilot)],
    }


def print_report(rep: dict) -> None:
    print(f"E2  {rep['n']} questions ({rep['answerable']} answerable, {rep['n'] - rep['answerable']} "
          f"unanswerable, {rep['roman_hi_bn']} in Hindi/Bengali typed in Roman script)\n")
    print(f"    {'metric':<22}{'pilot (consultant)':>20}{'this prototype':>17}")
    print("    " + "-" * 59)
    for k in rep["prototype"]:
        print(f"    {k:<22}{rep['pilot'][k]:>20.3f}{rep['prototype'][k]:>17.3f}")
    print("\n    recall@5 by language:  " + "   ".join(
        f"{lang} {rep['recall_by_language']['pilot'][lang]:.2f} -> {v:.2f}"
        for lang, v in rep["recall_by_language"]["prototype"].items()))
    print()
    if rep["failures"]:
        print("    Failures:")
        for f in rep["failures"]:
            print(f"      {f['id']} {f['q']}\n          -> {f['answer'][:110]}"
                  f"\n          reason: {f['reason'] or '-'} {('| ' + f['note']) if f['note'] else ''}")


if __name__ == "__main__":
    print_report(report())
