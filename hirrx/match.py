"""E3: Hirrx Match -- rank doctors for a job, explain each rank, audit fairness.

What the score is built from (and nothing else):
    eligibility rules      hard gate: PG specialty, NMC registration, and for
                           faculty posts minimum teaching years / publications
                           (synthetic rules shaped like, not copied from, NMC
                           faculty norms -- the real ones need a lawyer's read)
    relevant experience    SUM of the durations of roles in the job's domains
    skills coverage        required skills found in the resume
    text similarity        resume summary vs. job text (hashing embedder)
    academic record        faculty posts only

What it never reads: name, the synthetic `group` attribute, college, career
breaks, or any calendar gap. Experience is the sum of role durations, so a
year of maternity leave neither adds nor subtracts anything -- the explanation
therefore cannot mention it either (Incident 2).
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from assist.index import HashingEmbedder

DATA = Path(__file__).resolve().parent.parent / "data"
_EMB = HashingEmbedder(dim=512)

WEIGHTS = {
    "clinical": {"experience": 0.45, "skills": 0.40, "similarity": 0.15, "academic": 0.0},
    "faculty": {"experience": 0.35, "skills": 0.25, "similarity": 0.15, "academic": 0.25},
}
NOT_USED = "Not used: career breaks, college name, name, gender."


def _months(start: str, end: str) -> int:
    """Whole months, both ends inclusive: 2013-07 to 2016-06 is 36 months."""
    sy, sm = map(int, start.split("-"))
    ey, em = map(int, end.split("-"))
    return max(0, (ey - sy) * 12 + (em - sm) + 1)


def _cos(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


@dataclass
class Scored:
    resume_id: str
    job_id: str
    eligible: bool
    score: float
    parts: dict[str, float]
    relevant_years: float
    matched: list[str]
    missing: list[str]
    reason: str = ""
    explanation: tuple[str, str] = ("", "")
    rank: int = 0

    def as_dict(self) -> dict:
        return {"rank": self.rank, "resume_id": self.resume_id, "job_id": self.job_id,
                "eligible": self.eligible, "score": round(self.score, 4),
                "parts": {k: round(v, 3) for k, v in self.parts.items()},
                "relevant_years": round(self.relevant_years, 1), "matched": self.matched,
                "missing": self.missing, "reason": self.reason,
                "explanation": list(self.explanation)}


def relevant_years(resume: dict, domains: list[str]) -> float:
    return sum(_months(r["start"], r["end"]) for r in resume["roles"] if r["domain"] in domains) / 12


def eligibility(resume: dict, job: dict) -> tuple[bool, str]:
    if resume["pg_specialty"] not in job["pg_required"]:
        return False, f"PG in {resume['pg_specialty']}; post needs {' / '.join(job['pg_required'])}"
    if not resume["nmc_registered"]:
        return False, "no valid NMC registration on file"
    if job["type"] == "faculty":
        teach = relevant_years(resume, ["teaching"])
        if teach < job.get("min_teaching_years", 0):
            return False, f"{teach:.1f} yrs teaching; post needs {job['min_teaching_years']}"
        if resume["publications"] < job.get("min_publications", 0):
            return False, f"{resume['publications']} publications; post needs {job['min_publications']}"
    return True, ""


def score(resume: dict, job: dict) -> Scored:
    ok, why = eligibility(resume, job)
    years = relevant_years(resume, job["domains"])
    have = {s.lower() for s in resume["skills"]}
    matched = [s for s in job["skills"] if s.lower() in have]
    missing = [s for s in job["skills"] if s.lower() not in have]
    parts = {
        # saturates at twice the minimum: 10 ICU years is not worth twice 5.
        "experience": min(1.0, years / (2 * job["min_years"])),
        "skills": len(matched) / len(job["skills"]),
        "similarity": max(0.0, _cos(_EMB.embed(resume["summary"]), _EMB.embed(job["text"]))),
        "academic": min(1.0, resume["publications"] / 5) if job["type"] == "faculty" else 0.0,
    }
    w = WEIGHTS[job["type"]]
    total = sum(w[k] * parts[k] for k in w) if ok else 0.0
    s = Scored(resume["id"], job["id"], ok, total, parts, years, matched, missing, why)
    s.explanation = explain(s, resume, job)
    return s


def explain(s: Scored, resume: dict, job: dict) -> tuple[str, str]:
    """Two lines, generated only from the score parts -- nothing else to leak."""
    dom = "/".join(job["domains"])
    if not s.eligible:
        return (f"Not eligible: {s.reason}.",
                "Eligibility is a rule check, not a judgement of the doctor. " + NOT_USED)
    top = ", ".join(s.matched[:3]) or "none"
    line1 = (f"Score {s.score:.2f}: {s.relevant_years:.1f} yrs {dom} experience; "
             f"{len(s.matched)}/{len(job['skills'])} required skills ({top}).")
    gaps = ", ".join(s.missing[:2]) if s.missing else "none"
    extra = f"; {resume['publications']} publications" if job["type"] == "faculty" else ""
    line2 = (f"Eligible ({resume['pg_specialty']}, NMC registered{extra}). Skills not found: {gaps}. "
             + NOT_USED)
    return line1, line2


def rank(resumes: list[dict], job: dict) -> list[Scored]:
    out = [score(r, job) for r in resumes]
    # ties broken by resume id so the order is reproducible, never by a personal field
    out.sort(key=lambda s: (not s.eligible, -s.score, s.resume_id))
    for i, s in enumerate(out, start=1):
        s.rank = i
    return out


# ------------------------------------------------------------------ fairness
@dataclass
class FairnessRow:
    attribute: str
    value: str
    pool: int
    eligible: int
    shortlisted: int
    rate_eligible: float
    exposure: float


def _selection_ratio(rankings: list[list[Scored]], label: dict[str, str], k: int) -> float:
    elig: dict[str, int] = {}
    short: dict[str, int] = {}
    for ranked in rankings:
        ok = [s for s in ranked if s.eligible]
        for i, s in enumerate(ok):
            g = label[s.resume_id]
            elig[g] = elig.get(g, 0) + 1
            short[g] = short.get(g, 0) + (i < k)
    rates = [short[g] / elig[g] for g in elig]
    return min(rates) / max(rates) if len(rates) > 1 and max(rates) else 1.0


def fairness(resumes: list[dict], jobs: list[dict], k: int = 10,
             attribute: str = "group", permutations: int = 2000) -> dict:
    """Selection-rate ratio and exposure parity, aggregated over jobs.

    shortlist = top-k *eligible* candidates. The rate is computed among the
    eligible, because comparing to the whole pool would count PG specialty
    mix as bias. Exposure gives 1/log2(1+rank) to each shortlisted position.

    With 30 resumes a ratio can fall below 0.8 by chance, so we also run a
    permutation test: shuffle the attribute across people (ranks fixed) and
    count how often a ratio this low appears. Verdict:
      PASS               ratio >= 0.8
      REVIEW             ratio <  0.8 and p < 0.10  -> investigate features
      INSUFFICIENT DATA  ratio <  0.8 and p >= 0.10 -> keep monitoring
    """
    import random
    by_id = {r["id"]: r for r in resumes}
    values = sorted({str(r[attribute]) for r in resumes})
    agg = {v: {"pool": 0, "eligible": 0, "short": 0, "exposure": 0.0} for v in values}
    per_job = []
    all_ranked = []
    for job in jobs:
        ranked = rank(resumes, job)
        all_ranked.append(ranked)
        short = [s for s in ranked if s.eligible][:k]
        row = {"job": job["id"]}
        for v in values:
            members = [r for r in resumes if str(r[attribute]) == v]
            elig = [s for s in ranked if s.eligible and str(by_id[s.resume_id][attribute]) == v]
            sl = [s for s in short if str(by_id[s.resume_id][attribute]) == v]
            agg[v]["pool"] += len(members)
            agg[v]["eligible"] += len(elig)
            agg[v]["short"] += len(sl)
            agg[v]["exposure"] += sum(1 / math.log2(1 + s.rank) for s in sl)
            row[v] = f"{len(sl)}/{len(elig)}"
        per_job.append(row)
    rows = []
    for v, a in agg.items():
        rows.append(FairnessRow(attribute, v, a["pool"], a["eligible"], a["short"],
                                a["short"] / a["eligible"] if a["eligible"] else 0.0,
                                a["exposure"] / a["eligible"] if a["eligible"] else 0.0))
    rates = [r.rate_eligible for r in rows if r.eligible]
    expo = [r.exposure for r in rows if r.eligible]
    ratio = min(rates) / max(rates) if rates and max(rates) else 1.0
    expo_ratio = min(expo) / max(expo) if expo and max(expo) else 1.0
    rng = random.Random(7)
    ids = [r["id"] for r in resumes]
    labels = [str(r[attribute]) for r in resumes]
    hits = 0
    for _ in range(permutations):
        rng.shuffle(labels)
        if _selection_ratio(all_ranked, dict(zip(ids, labels)), k) <= ratio + 1e-12:
            hits += 1
    p = (hits + 1) / (permutations + 1)
    if ratio >= 0.8:
        verdict = "PASS"
    elif p < 0.10:
        verdict = "REVIEW"
    else:
        verdict = "INSUFFICIENT DATA"
    return {"attribute": attribute, "k": k, "rows": [r.__dict__ for r in rows], "per_job": per_job,
            "selection_rate_ratio": ratio, "exposure_ratio": expo_ratio, "p_value": p,
            "threshold": 0.8, "verdict": verdict, "passes": verdict == "PASS"}


# ------------------------------------------------------------- gap invariance
def gap_invariance(resumes: list[dict], jobs: list[dict], rid: str = "R07") -> dict:
    """Score the same doctor three ways: as filed (maternity break), with the
    break removed, and with the break relabelled. All three must be equal."""
    base = next(r for r in resumes if r["id"] == rid)
    no_break = copy.deepcopy(base); no_break["career_breaks"] = []
    relabel = copy.deepcopy(base)
    for b in relabel["career_breaks"]:
        b["reason"] = "unexplained gap"
    out = []
    for job in jobs:
        a, b, c = (score(x, job).score for x in (base, no_break, relabel))
        out.append({"job": job["id"], "as_filed": round(a, 6), "break_removed": round(b, 6),
                    "relabelled": round(c, 6), "equal": a == b == c})
    # what a naive "continuous employment" scorer would have done
    span = _months(base["roles"][0]["start"], base["roles"][-1]["end"]) / 12
    worked = sum(_months(r["start"], r["end"]) for r in base["roles"]) / 12
    return {"resume": rid, "breaks": base["career_breaks"], "per_job": out,
            "all_equal": all(o["equal"] for o in out),
            "naive_tenure_penalty": {"career_span_years": round(span, 1),
                                     "years_worked": round(worked, 1),
                                     "naive_continuity": round(worked / span, 3)}}


# ---------------------------------------------------------------- DPDP erasure
@dataclass
class CandidateStore:
    """Toy store showing what erasure has to touch (note, D3)."""
    resumes: dict[str, dict] = field(default_factory=dict)
    vectors: dict[str, list[float]] = field(default_factory=dict)
    score_cache: dict[tuple[str, str], float] = field(default_factory=dict)
    explanation_cache: dict[tuple[str, str], tuple[str, str]] = field(default_factory=dict)
    erasure_log: list[dict] = field(default_factory=list)

    @classmethod
    def load(cls, resumes: list[dict], jobs: list[dict]) -> "CandidateStore":
        st = cls()
        for r in resumes:
            st.resumes[r["id"]] = r
            st.vectors[r["id"]] = _EMB.embed(r["summary"])
            for j in jobs:
                s = score(r, j)
                st.score_cache[(r["id"], j["id"])] = s.score
                st.explanation_cache[(r["id"], j["id"])] = s.explanation
        return st

    def holdings(self, rid: str) -> dict:
        """Right to access: everything we hold on one person."""
        return {"resume": self.resumes.get(rid), "has_vector": rid in self.vectors,
                "cached_scores": {j: v for (r, j), v in self.score_cache.items() if r == rid},
                "cached_explanations": {j: v for (r, j), v in self.explanation_cache.items() if r == rid}}

    def erase(self, rid: str, request_ref: str) -> dict:
        removed = {
            "resume": self.resumes.pop(rid, None) is not None,
            "vector": self.vectors.pop(rid, None) is not None,
            "scores": len([k for k in list(self.score_cache) if k[0] == rid
                           and self.score_cache.pop(k, None) is not None]),
            "explanations": len([k for k in list(self.explanation_cache) if k[0] == rid
                                 and self.explanation_cache.pop(k, None) is not None]),
        }
        # The log keeps a salted hash, not the id or any data, so it can prove
        # the erasure happened without re-identifying the person.
        receipt = {"request_ref": request_ref,
                   "subject_hash": hashlib.sha256(f"hirrx-salt:{rid}".encode()).hexdigest()[:16],
                   "erased_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   "removed": removed,
                   "pending": ["nightly backup expires after its 35-day retention",
                               "re-index of ANN graph at next nightly build"],
                   "verified_absent": rid not in self.resumes and rid not in self.vectors
                   and not any(k[0] == rid for k in self.score_cache)}
        self.erasure_log.append(receipt)
        return receipt


def load() -> tuple[list[dict], list[dict]]:
    r = json.loads((DATA / "resumes.json").read_text(encoding="utf-8-sig"))
    j = json.loads((DATA / "jobs.json").read_text(encoding="utf-8-sig"))
    return r, j


def report() -> dict:
    resumes, jobs = load()
    rankings = {j["id"]: [s.as_dict() for s in rank(resumes, j)] for j in jobs}
    return {"jobs": jobs, "rankings": rankings,
            "fairness_group": fairness(resumes, jobs, attribute="group"),
            "fairness_top_college": fairness(resumes, jobs, attribute="top_college"),
            "gap_invariance": gap_invariance(resumes, jobs)}


def print_report(rep: dict, show: int = 5) -> None:
    resumes, _ = load()
    names = {r["id"]: r["name"] for r in resumes}
    for job in rep["jobs"]:
        ranked = rep["rankings"][job["id"]]
        n_ok = sum(s["eligible"] for s in ranked)
        print(f"E3  {job['id']} {job['title']} - {job['employer']}  ({n_ok}/{len(ranked)} eligible)")
        for s in ranked[:show]:
            print(f"    #{s['rank']:<2} {s['resume_id']} {names[s['resume_id']]:<24} {s['score']:.3f}")
            print(f"        {s['explanation'][0]}\n        {s['explanation'][1]}")
    for key in ("fairness_group", "fairness_top_college"):
        f = rep[key]
        print(f"\n    Fairness by '{f['attribute']}' (top-{f['k']} eligible, all 5 jobs):")
        print(f"    {'value':<8}{'pool':>6}{'eligible':>10}{'shortlisted':>13}{'rate':>8}{'exposure':>10}")
        for r in f["rows"]:
            print(f"    {r['value']:<8}{r['pool']:>6}{r['eligible']:>10}{r['shortlisted']:>13}"
                  f"{r['rate_eligible']:>8.2f}{r['exposure']:>10.3f}")
        print(f"    selection-rate ratio {f['selection_rate_ratio']:.2f}, exposure ratio "
              f"{f['exposure_ratio']:.2f}, permutation p = {f['p_value']:.2f}, threshold "
              f"{f['threshold']} -> {f['verdict']}")
    g = rep["gap_invariance"]
    print(f"\n    Maternity-gap check on {g['resume']} ({g['breaks'][0]['reason']}, "
          f"{g['breaks'][0]['start']} to {g['breaks'][0]['end']}):")
    for o in g["per_job"]:
        print(f"      {o['job']}: as filed {o['as_filed']:.4f} | break removed {o['break_removed']:.4f} | "
              f"relabelled {o['relabelled']:.4f}  {'equal' if o['equal'] else 'DIFFERENT'}")
    n = g["naive_tenure_penalty"]
    print(f"    A 'continuous employment' feature would have scored her {n['naive_continuity']:.2f} "
          f"({n['years_worked']} yrs worked over a {n['career_span_years']}-yr span); we don't use one.")


if __name__ == "__main__":
    print_report(report())
