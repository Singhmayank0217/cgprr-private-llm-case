"""Grounded answering: query analysis -> retrieval -> answer -> numeric guard.

The generator here is deliberately not an LLM. For fee, bond and seat
questions -- the ones where a wrong number hurts a family -- the production
design (note, section C) answers from the verified table row and only lets
the LLM phrase the surrounding text. This module *is* that deterministic path:
the number is copied character-for-character from the row it cites.

`naive_answer` reproduces the consultant's pilot behaviour (BM25 only, no
session or status filter, first number wins, cite the top document) so the
evaluation can show what the guard and the filters actually buy.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import numbers
from .index import COLLEGES, Chunk, Filters, Hit, Index, QueryEntities
from .text import SESSION_PATTERNS, detect_language, fold, tokens

_ALIASES: dict[str, str] = {}
for code, info in COLLEGES.items():
    _ALIASES[code.lower()] = code
    _ALIASES[info["city"].lower()] = code
    words = info["name"].lower().split()
    _ALIASES[" ".join(words[:2])] = code           # "ganga valley", "sundarban medical"
    _ALIASES[words[0]] = code                      # "ganga", "sundarban", "aravalli" ...
_ALIASES.update({"gurgaon": "AHMC", "konark": "KCMC", "deccan": "DPIMS", "narmada": "RNMC",
                 "rewa": "RNMC", "sundorbon": "SMC", "sundarbon": "SMC"})
_MONEY_CUE = re.compile(r"\b(kitna|kitni|kitne|koto|kato|how much|cost|charges?|rupees|taka|rs|amount)\b")

_STATES = {"bihar": "Bihar", "haryana": "Haryana", "hariyana": "Haryana", "bengal": "West Bengal",
           "odisha": "Odisha", "orissa": "Odisha", "maharashtra": "Maharashtra",
           "madhya": "Madhya Pradesh", "mp": "Madhya Pradesh", "kerala": "Kerala",
           "punjab": "Punjab", "rajasthan": "Rajasthan", "tamil": "Tamil Nadu",
           "karnataka": "Karnataka", "up": "Uttar Pradesh", "uttar": "Uttar Pradesh"}

# Acronyms that are not colleges.
_NOT_INSTITUTIONS = {"NEET", "MBBS", "NRI", "MCC", "UG", "PG", "BDS", "MD", "MS", "ICU", "OBC",
                     "SC", "ST", "EWS", "NMC", "INR", "RS", "DM", "DNB", "AM", "PM", "UP", "MP",
                     "PDF", "ID", "HR", "WB", "OK"}
_KNOWN_OUTSIDE = re.compile(r"\b(aiims|jipmer|cmc|kmc|afmc|mamc|bhu|amu|igims|pgimer|"
                            r"nil ?ratan|rg ?kar|calcutta medical)\b", re.I)


@dataclass
class QueryInfo:
    text: str
    lang: str
    session: str
    session_source: str          # explicit | previous | current | default
    college: str | None
    state: str | None
    intent: str                  # tuition | hostel | deposit | bond | seats | cutoff | total | general
    quota: str | None
    unknown_institution: str | None
    requested_session_missing: bool = False

    def entities(self) -> QueryEntities:
        kinds = {"tuition": ("fee_notice",), "hostel": ("fee_notice",), "deposit": ("fee_notice",),
                 "total": ("fee_notice",), "bond": ("bond_rule",), "seats": ("seat_matrix",)}
        terms = {"tuition": ("tuition",), "hostel": ("hostel",),
                 "deposit": ("deposit", "caution"), "bond": ("bond", "service"),
                 "seats": (self.quota or "total",)}
        return QueryEntities(self.college, self.state, terms.get(self.intent, ()),
                             kinds.get(self.intent, ()))


def analyse(q: str, index: Index) -> QueryInfo:
    low = fold(q)
    toks = tokens(q, index.vocab)
    tokset = set(toks)
    # session
    session, source, missing = index.latest_session, "default", False
    for pat, kind in SESSION_PATTERNS:
        m = pat.search(low)
        if not m:
            continue
        if kind == "explicit":
            s = f"20{m.group(1)}-{m.group(2)[-2:]}"
            missing = s not in index.sessions
            session, source = s, "explicit"
        elif kind == "previous":
            i = index.sessions.index(index.latest_session)
            session, source = (index.sessions[i - 1] if i > 0 else session), "previous"
        else:
            source = "current"
        break
    # college: longest alias first so "ganga valley" beats "ganga"
    college = None
    for alias in sorted(_ALIASES, key=len, reverse=True):
        if re.search(rf"\b{re.escape(alias)}(?:er|e|ke|ka|ki|r)?\b", low):
            college = _ALIASES[alias]
            break
    state = None
    for k, v in _STATES.items():
        if re.search(rf"\b{k}(?:er|e|ke|ka|ki|r)?\b", low):
            state = v
            break
    if college and not state:
        state = COLLEGES[college]["state"]
    # an institution we do not hold documents for?
    unknown = None
    m = _KNOWN_OUTSIDE.search(q)
    if m and not college:
        unknown = m.group(0)
    else:
        for acr in re.findall(r"\b[A-Z]{3,6}\b", q):
            if acr not in _NOT_INSTITUTIONS and acr.lower() not in _ALIASES and not college:
                unknown = acr
                break
    # intent. Money questions need a money cue, so "when does the hostel gate
    # close" is not mistaken for a hostel *fee* question.
    money = "fee" in tokset or bool(_MONEY_CUE.search(low))
    if {"cutoff", "rank"} & tokset:
        intent = "cutoff"
    elif {"seats", "intake"} & tokset:
        intent = "seats"
    elif ("total" in tokset or "overall" in tokset) and money:
        intent = "total"
    elif "bond" in tokset:
        intent = "bond"
    elif {"hostel", "mess"} & tokset and money:
        intent = "hostel"
    elif {"deposit", "caution", "refundable"} & tokset or ("security" in tokset and money):
        intent = "deposit"
    elif {"tuition", "fee"} & tokset:
        intent = "tuition"
    else:
        intent = "general"
    quota = next((qq for qq in ("nri", "management", "state") if qq in tokset), None)
    return QueryInfo(q, detect_language(q), session, source, college, state, intent, quota,
                     unknown, missing)


# --------------------------------------------------------------- templates
def _college_name(code: str) -> str:
    return f"{COLLEGES[code]['name']} ({code})"


T = {
    "fee": {
        "en": "The {label} at {college} for session {session} is {value}.",
        "hi-Latn": "{college} mein session {session} ki {label} {value} hai.",
        "bn-Latn": "{college}-e session {session}-er {label} {value}.",
    },
    "bond": {
        "en": "For session {session}, the {state} service bond for state quota MBBS students is {value}.",
        "hi-Latn": "Session {session} ke liye {state} ka state quota MBBS service bond {value} hai.",
        "bn-Latn": "Session {session}-e {state}-er state quota MBBS service bond {value}.",
    },
    "service": {
        "en": "The bond also requires {value} of {what}.",
        "hi-Latn": "Iske saath {value} ki {what} karni hoti hai.",
        "bn-Latn": "Er sathe {value} {what} korte hoy.",
    },
    "seats": {
        "en": "{college} has {value} seats under '{label}' for session {session}.",
        "hi-Latn": "{college} mein session {session} ke liye '{label}' mein {value} seats hain.",
        "bn-Latn": "{college}-e session {session}-e '{label}'-e {value}-ti seat ache.",
    },
    "general": {"en": "{sentence}", "hi-Latn": "{sentence}", "bn-Latn": "{sentence}"},
    "refuse": {
        "en": "I can't find this in the official documents I hold{scope}. Please confirm with a NEET.info counsellor instead of relying on a guess.",
        "hi-Latn": "Mujhe official documents{scope} mein iska pakka jawab nahi mila. Kripya NEET.info counsellor se confirm karein, andaaze par bharosa na karein.",
        "bn-Latn": "Official document{scope}-e eta nishchit bhabe pelam na. Anuman-er upor bharsa na kore NEET.info counsellor-er sathe kotha bolun.",
    },
}


@dataclass
class Answer:
    query: QueryInfo
    text: str
    refused: bool
    reason: str = ""
    sentences: list[tuple[str, list[str]]] = field(default_factory=list)   # after guard
    draft: list[tuple[str, list[str]]] = field(default_factory=list)       # before guard
    hits: list[Hit] = field(default_factory=list)
    guard: numbers.GuardResult | None = None

    @property
    def cited_docs(self) -> list[str]:
        out: list[str] = []
        for _, cites in self.sentences:
            for c in cites:
                d = c.split("#")[0]
                if d not in out:
                    out.append(d)
        return out

    def as_dict(self) -> dict:
        return {
            "question": self.query.text, "language": self.query.lang,
            "session": self.query.session, "session_source": self.query.session_source,
            "college": self.query.college, "state": self.query.state,
            "intent": self.query.intent, "refused": self.refused, "reason": self.reason,
            "answer": self.text, "citations": self.cited_docs,
            "sentences": [{"text": s, "cites": c} for s, c in self.sentences],
            "draft": [{"text": s, "cites": c} for s, c in self.draft],
            "guard": None if not self.guard else {
                "passed": self.guard.passed,
                "violations": [{"sentence": v.sentence, "number": v.number, "cited": v.cited}
                               for v in self.guard.violations]},
            "retrieved": [{"chunk": h.chunk.id, "doc": h.chunk.doc.id, "score": round(h.score, 3),
                           "bm25_rank": h.bm25_rank, "dense_rank": h.dense_rank, "why": h.why,
                           "text": h.chunk.text} for h in self.hits[:8]],
        }


def _render(answer_sents: list[tuple[str, list[str]]]) -> str:
    return " ".join(f"{s} [{', '.join(sorted({c.split('#')[0] for c in cites}))}]"
                    for s, cites in answer_sents)


def _refuse(qi: QueryInfo, hits: list[Hit], reason: str, draft=None, guard=None) -> Answer:
    scope = {"en": f" for session {qi.session}", "hi-Latn": f" (session {qi.session})",
             "bn-Latn": f" (session {qi.session})"}[qi.lang]
    return Answer(qi, T["refuse"][qi.lang].format(scope=scope), True, reason,
                  hits=hits, draft=draft or [], guard=guard)


def _row(hits: list[Hit], qi: QueryInfo, kind: str, terms: tuple[str, ...]) -> Chunk | None:
    for h in hits[:5]:
        c = h.chunk
        if c.doc.kind != kind or not c.row_label:
            continue
        if kind in ("fee_notice", "seat_matrix") and c.doc.college != qi.college:
            continue
        if kind == "bond_rule" and c.doc.state != qi.state:
            continue
        if any(t in fold(c.row_label) for t in terms):
            return c
    return None


def answer(q: str, index: Index, k: int = 10) -> Answer:
    qi = analyse(q, index)
    hits = index.search(q, Filters(session=qi.session), k=k, entities=qi.entities())

    # --- refusals we can decide before generating anything
    if qi.requested_session_missing:
        return _refuse(qi, hits, f"no documents for session {qi.session}")
    if qi.unknown_institution:
        return _refuse(qi, hits, f"no documents for '{qi.unknown_institution}'")
    if qi.intent == "cutoff":
        return _refuse(qi, hits, "no cut-off data in the index")
    if qi.intent == "total":
        # The total is a sum over 4.5 years; no source states it verbatim, and
        # the guard would (rightly) block a computed figure. See README.
        return _refuse(qi, hits, "total cost is not stated verbatim in any source")
    if qi.intent in ("tuition", "hostel", "deposit", "seats") and not qi.college:
        return _refuse(qi, hits, "which college? none recognised in the question")
    if qi.intent in ("tuition", "hostel", "deposit") and qi.quota == "nri":
        return _refuse(qi, hits, "NRI quota fees are not in the indexed notices")

    draft: list[tuple[str, list[str]]] = []
    lang = qi.lang
    if qi.intent in ("tuition", "hostel", "deposit"):
        terms = {"tuition": ("tuition",), "hostel": ("hostel",), "deposit": ("deposit", "caution")}[qi.intent]
        row = _row(hits, qi, "fee_notice", terms)
        if row:
            draft.append((T["fee"][lang].format(label=row.row_label.lower(), college=_college_name(qi.college),
                                                session=row.doc.session, value=row.row_value), [row.id]))
    elif qi.intent == "bond":
        if not qi.state:
            return _refuse(qi, hits, "which state? none recognised in the question")
        row = _row(hits, qi, "bond_rule", ("bond amount",))
        svc = _row(hits, qi, "bond_rule", ("compulsory",))
        if row:
            draft.append((T["bond"][lang].format(session=row.doc.session, state=qi.state,
                                                 value=row.row_value), [row.id]))
        if row and svc:
            draft.append((T["service"][lang].format(value=svc.row_value, what=svc.row_label.lower()),
                          [svc.id]))
    elif qi.intent == "seats":
        term = qi.quota or "total"
        row = _row(hits, qi, "seat_matrix", (term,))
        if row:
            draft.append((T["seats"][lang].format(college=_college_name(qi.college), value=row.row_value,
                                                  label=row.row_label, session=row.doc.session), [row.id]))
    else:
        draft = _extractive(q, qi, hits, index)

    if not draft:
        return _refuse(qi, hits, "no supporting row/passage in the top-5 results")
    g = numbers.guard(draft, {c.id: c.text for c in index.chunks})
    if not g.kept:
        return _refuse(qi, hits, "numeric guard blocked every sentence", draft, g)
    return Answer(qi, _render(g.kept), False, "", g.kept, draft, hits, g)


def _extractive(q: str, qi: QueryInfo, hits: list[Hit], index: Index) -> list[tuple[str, list[str]]]:
    """Pick the best-supported sentence for open questions; refuse if weak."""
    q_tok = {t for t in tokens(q, index.vocab) if len(t) > 2}
    cands: list[tuple[int, int, str, str, str]] = []   # (overlap, order, sentence, chunk id, doc id)
    order = 0
    for h in hits[:3]:
        if h.score < 0.55:
            continue
        for sent in re.split(r"(?<=[.!?])\s+", h.chunk.text):
            sent = sent.strip()
            order += 1
            if not sent or fold(sent).rstrip(".") == fold(h.chunk.doc.title).rstrip("."):
                continue   # a document title is not an answer
            ov = len(q_tok & set(tokens(sent, index.vocab)))
            cands.append((ov, -order, sent, h.chunk.id, h.chunk.doc.id))
    if not cands:
        return []
    cands.sort(reverse=True)
    best = cands[0]
    if best[0] < 2:
        return []
    out = [best]
    # one supporting sentence from the same document, if it shares a term
    for c in cands[1:]:
        if c[4] == best[4] and c[0] >= 1 and c[2] != best[2]:
            out.append(c)
            break
    out.sort(key=lambda c: (c[3], -c[1]))
    return [(T["general"][qi.lang].format(sentence=c[2]), [c[3]]) for c in out]


# ----------------------------------------------------------- the old pilot
def naive_answer(q: str, index: Index, k: int = 10) -> Answer:
    """Consultant-style pipeline: BM25 only, no session/status/source filter,
    no entity checks; the first matching sentence with a number anywhere in
    the top 3 is returned, citing only the top document."""
    qi = analyse(q, index)
    hits = index.search(q, Filters(session=None, official_only=False, active_only=False),
                        k=k, use_dense=False, use_rerank=False, plain=True)
    if not hits:
        return _refuse(qi, hits, "no hits")
    key = {"tuition": "tuition", "hostel": "hostel", "deposit": "deposit", "bond": "bond",
           "seats": "quota", "total": "tuition"}.get(qi.intent)
    money = qi.intent in ("tuition", "hostel", "deposit", "bond", "total")
    # The pilot cited a whole document, so it is judged against every chunk of it.
    top_doc = hits[0].chunk.doc.id
    top_id = [c.id for c in index.chunks if c.doc.id == top_doc]
    for h in hits[:3]:
        for sent in re.split(r"(?<=[.!?])\s+", h.chunk.text):
            if money and not re.search(r"\b(rs|lakh)\b", fold(sent)):
                continue   # an LLM asked for a fee answers with a rupee figure
            if numbers.extract(sent) and (key is None or key in fold(sent)):
                draft = [(sent.strip(), top_id)]
                return Answer(qi, _render(draft), False, "", draft, draft, hits, None)
    draft = [(hits[0].chunk.text, top_id)]
    return Answer(qi, _render(draft), False, "", draft, draft, hits, None)
