"""Numeric guard.

Rule: every number in an answer must appear in a chunk that the *same
sentence* cites. Not "somewhere in the retrieved set" -- that is exactly how
Incident 1 happened (INR 5 lakh came from a different state's notice that was
sitting in the same retrieved chunk set while the sentence cited the Haryana
notice).

"Appear" means same value after normalisation, so "Rs 12.4 lakh" in an answer
is accepted against "Rs 12,40,000" in the source, but "Rs 12 lakh" is not.
Nothing is rounded. Session years ("2026-27") and phone-style digit groups are
compared as strings.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_MULT = {"lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "l": 1e5,
         "crore": 1e7, "crores": 1e7, "cr": 1e7, "k": 1e3, "thousand": 1e3,
         "hazar": 1e3, "hajar": 1e3}

_SESSION = re.compile(r"\b(20\d\d)\s*[-/–]\s*(20)?(\d\d)\b")
_DIGIT_GROUP = re.compile(r"\b\d+(?:-\d+){2,}\b")            # 1800-000-0000
_CITATION = re.compile(r"\[[A-Z0-9][A-Z0-9\-_, ]*\]")       # [FEE-GVIMS-2026-27]
_NUM = re.compile(
    r"(?<![\w.])(\d{1,3}(?:,\d{2,3})+|\d+(?:\.\d+)?)"         # 12,40,000 | 1,240,000 | 12.4 | 150
    r"(?:\s*(lakhs?|lacs?|crores?|cr|thousand|hazar|hajar|k|l)\b)?",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Mention:
    raw: str
    value: float | str   # float for quantities, str for sessions / digit groups


def _session_str(m: re.Match[str]) -> str:
    return f"{m.group(1)}-{m.group(3)}"


def extract(text: str) -> list[Mention]:
    """All numeric mentions in `text`, citation brackets removed first."""
    text = _CITATION.sub(" ", text)
    found: list[Mention] = []
    for m in _SESSION.finditer(text):
        found.append(Mention(m.group(0), _session_str(m)))
    text = _SESSION.sub(" ", text)
    for m in _DIGIT_GROUP.finditer(text):
        found.append(Mention(m.group(0), m.group(0)))
    text = _DIGIT_GROUP.sub(" ", text)
    for m in _NUM.finditer(text):
        digits, unit = m.group(1), (m.group(2) or "").lower()
        try:
            value = float(digits.replace(",", ""))
        except ValueError:  # pragma: no cover - regex guarantees digits
            continue
        value *= _MULT.get(unit, 1.0)
        found.append(Mention(m.group(0).strip(), round(value, 6)))
    return found


def values(text: str) -> set[float | str]:
    return {m.value for m in extract(text)}


@dataclass
class Violation:
    sentence: str
    number: str
    cited: list[str]


@dataclass
class GuardResult:
    passed: bool
    kept: list[tuple[str, list[str]]] = field(default_factory=list)
    violations: list[Violation] = field(default_factory=list)


def check_sentence(sentence: str, cited_texts: list[str]) -> list[str]:
    """Return the raw numbers in `sentence` that no cited text supports."""
    support: set[float | str] = set()
    for t in cited_texts:
        support |= values(t)
    return [m.raw for m in extract(sentence) if m.value not in support]


def guard(sentences: list[tuple[str, list[str]]], chunk_text: dict[str, str]) -> GuardResult:
    """Drop any sentence carrying an unsupported number.

    `sentences` is a list of (sentence, [cited chunk ids]). A sentence with a
    number and no citation always fails.
    """
    res = GuardResult(passed=True)
    for sent, cites in sentences:
        texts = [chunk_text[c] for c in cites if c in chunk_text]
        bad = check_sentence(sent, texts)
        if bad:
            res.passed = False
            res.violations.extend(Violation(sent, b, cites) for b in bad)
        else:
            res.kept.append((sent, cites))
    return res
