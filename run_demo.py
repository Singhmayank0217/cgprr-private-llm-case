"""One command for everything in Part E.

    python run_demo.py           # tests, Q&A demo, E2 table, E3 report, capacity summary
    python run_demo.py --serve   # the same, then the local web UI on http://127.0.0.1:8765

Python 3.10+ and nothing else: no pip install, no model download, no network.
"""
from __future__ import annotations

import argparse
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

if hasattr(sys.stdout, "reconfigure"):          # Windows consoles default to cp1252
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def rule(title: str) -> None:
    print("\n" + "=" * 78 + f"\n{title}\n" + "=" * 78)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--serve", action="store_true", help="start the web UI afterwards")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()
    t0 = time.perf_counter()

    rule("E4  Unit tests")
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), top_level_dir=str(ROOT))
    sys.stdout.flush()
    result = unittest.TextTestRunner(stream=sys.stdout, verbosity=1).run(suite)
    if not result.wasSuccessful():
        print("Tests failed - stopping.")
        return 1

    from assist import numbers
    from assist.answer import answer, naive_answer
    from assist.evaluate import print_report, report
    from assist.index import Index

    index = Index()
    rule(f"E1  Grounded Q&A  ({len(index.docs)} documents, {len(index.chunks)} chunks, "
         f"default session {index.latest_session})")
    demo = [
        "Haryana private college bond kitna hai?",            # Incident 1 replay
        "SMC-te hostal-er phees koto lagbe?",
        "What is the hostel fee at DPIMS Pune for 2026-27?",  # corrigendum must win
        "Pichhle saal AHMC ki padhai ki fees kitni thi?",
        "What is the tuition fee at AIIMS Delhi?",            # must refuse
    ]
    chunks = {c.id: c.text for c in index.chunks}
    for q in demo:
        a = answer(q, index)
        p = naive_answer(q, index)
        g = numbers.guard(p.sentences, chunks)
        print(f"\nQ  {q}\n   [{a.query.lang}, session {a.query.session}, intent {a.query.intent}]")
        print(f"   prototype: {a.text}")
        if a.refused:
            print(f"              (refused: {a.reason})")
        verdict = "passes guard" if g.passed else "BLOCKED by guard: " + ", ".join(
            f"'{v.number}' not in {v.cited[0].split('#')[0]}" for v in g.violations)
        print(f"   pilot    : {p.text[:120]}{'...' if len(p.text) > 120 else ''}\n              -> {verdict}")

    rule("E2  Evaluation")
    print_report(report(index))
    print("\n    Why Q32 stays failed: the answer needs arithmetic (fee x 4.5 years + hostel + deposit).")
    print("    No source states the total, so any computed figure fails the numeric guard by design.")
    print("    Fix in production: a 'calculator' tool whose output cites its inputs, reviewed by a")
    print("    counsellor before we enable it. I chose a refusal over a number nobody signed off.")

    from hirrx.match import print_report as hirrx_print, report as hirrx_report
    rule("E3  Hirrx Match (top 3 per job shown; full lists in the web UI)")
    hirrx_print(hirrx_report(), show=3)

    from capacity.model import report as cap_report, run as cap_run
    rule("Parts B and F  capacity and cost model (python -m capacity.model --help)")
    print(cap_report(cap_run()))

    print(f"\nDone in {time.perf_counter() - t0:.1f}s.")
    if args.serve:
        from server import serve
        serve(args.port)
    else:
        print("Run `python run_demo.py --serve` for the web UI.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
