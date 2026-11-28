"""Text normalisation for English + Hindi/Bengali typed in Roman script.

Families write things like "SMC ka hostel fees kitna hai 2026-27" or
"Sundarban-er hostel fee koto lagbe". BM25 on raw tokens misses most of these
(Exhibit 4: recall@5 0.52 on Bengali-in-Roman). Two cheap fixes live here:

1. a small, hand-maintained lexicon that maps Romanised Hindi/Bengali words and
   common misspellings onto the English words the official documents use;
2. suffix stripping for Bengali/Hindi case markers glued to English nouns
   ("hostel-er", "college-ke", "bonder").

The lexicon is deliberately boring. In production it grows from the query log
(every query with zero BM25 hits goes to a counsellor review queue).
"""
from __future__ import annotations

import re
import unicodedata

# Romanised Hindi / Bengali / misspelling  ->  canonical English token(s).
# An empty string means "drop it" (question words, fillers).
LEXICON: dict[str, str] = {
    # fee words
    "fees": "fee", "phees": "fee", "fis": "fee", "fi": "fee", "shulk": "fee",
    "shulka": "fee", "kharcha": "fee", "khoroch": "fee", "lagbe": "fee",
    "lagega": "fee", "lagta": "fee", "lagti": "fee",
    "tuition": "tuition", "tution": "tuition", "tusion": "tuition",
    "padhai": "tuition", "porashona": "tuition", "poralekha": "tuition",
    "hostal": "hostel", "hostle": "hostel", "chhatravas": "hostel",
    "chatrabas": "hostel", "chhatrabas": "hostel", "mess": "mess",
    "khana": "mess", "khawa": "mess",
    "jama": "deposit", "jamaa": "deposit", "joma": "deposit",
    "zamanat": "deposit", "jamanat": "deposit", "security": "security",
    "refundable": "refundable", "wapas": "refundable", "ferot": "refundable",
    # bond words
    "bandh": "bond", "bondh": "bond", "anubandh": "bond", "bonds": "bond",
    "naukri": "service", "chakri": "service", "seva": "service",
    "penalty": "penalty", "jurmana": "penalty", "jorimana": "penalty",
    "saal": "year", "sal": "year", "baras": "year", "bochor": "year",
    "bochhor": "year", "bachhar": "year", "years": "year",
    # seats / cut-off
    "seat": "seats", "seet": "seats", "sit": "seats", "siten": "seats",
    "seatein": "seats", "aason": "seats", "ason": "seats", "asan": "seats",
    "cutoff": "cutoff", "cut": "cutoff", "katoff": "cutoff",
    "rank": "rank", "ranking": "rank",
    # places (common spellings)
    "bengal": "bengal", "bangla": "bengal", "bongo": "bengal",
    "haryana": "haryana", "hariyana": "haryana", "bihar": "bihar",
    "odisha": "odisha", "orissa": "odisha", "udisa": "odisha",
    # question words / fillers -> drop
    "kitna": "", "kitni": "", "kitne": "", "koto": "", "kato": "",
    "kya": "", "kia": "", "ki": "", "ka": "", "ke": "", "ko": "", "hai": "",
    "hain": "", "he": "", "h": "", "mein": "", "me": "", "mai": "", "se": "",
    "batao": "", "bataiye": "", "bolo": "", "bolun": "", "bolben": "",
    "janaben": "", "chahiye": "", "dena": "", "dite": "", "debe": "",
    "hobe": "", "ache": "", "achhe": "", "er": "", "r": "", "e": "",
    "the": "", "is": "", "a": "", "an": "", "of": "", "for": "", "at": "",
    "in": "", "what": "", "how": "", "much": "", "please": "", "pls": "",
    "plz": "", "and": "", "to": "", "do": "", "does": "", "i": "", "my": "",
    "aur": "", "ar": "", "o": "", "toh": "", "to,": "", "na": "", "bhai": "",
    "sir": "", "madam": "", "ji": "", "ta": "", "ti": "", "kotoh": "",
    "amar": "", "amake": "", "mujhe": "", "hum": "", "ami": "",
}

# Session phrases. Order matters: specific first.
_PREV = r"(pichhle|pichle|pichla|purane|last|previous|gato|goto|gotobochhor|agerer|ager)"
_THIS = r"(is|iss|ei|current|this|chalu|cholti)"
SESSION_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b20(\d\d)\s*[-/–]\s*(?:20)?(\d\d)\b"), "explicit"),
    (re.compile(rf"\b{_PREV}\s+(saal|sal|year|session|bochor|bochhor|bachhar|baras)\b"), "previous"),
    (re.compile(r"\bgotobochhor\b|\bgotobochor\b"), "previous"),
    (re.compile(rf"\b{_THIS}\s+(saal|sal|year|session|bochor|bochhor|baras)\b"), "current"),
]

_SUFFIXES = ("er", "ke", "ki", "ka", "te", "ta", "ra", "re", "der", "e", "r")
_TOKEN = re.compile(r"[a-z0-9]+")


def fold(text: str) -> str:
    """Lower-case and strip accents / smart quotes; keep digits and separators."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text.lower().replace("’", "'").replace("–", "-")


def _strip_suffix(tok: str, vocab: set[str]) -> str:
    if tok in vocab or tok in LEXICON:
        return tok
    for suf in _SUFFIXES:
        if tok.endswith(suf) and len(tok) - len(suf) >= 3:
            stem = tok[: -len(suf)]
            if stem in vocab or stem in LEXICON:
                return stem
    return tok


def tokens(text: str, vocab: set[str] | None = None) -> list[str]:
    """Tokenise and canonicalise. `vocab` lets suffix stripping see document words."""
    vocab = vocab or set()
    out: list[str] = []
    for raw in _TOKEN.findall(fold(text).replace("-", " ")):
        tok = _strip_suffix(raw, vocab)
        canon = LEXICON.get(tok, tok)
        if canon:
            out.extend(canon.split())
    return out


def detect_language(text: str) -> str:
    """Very rough: 'en', 'hi-Latn' or 'bn-Latn'. Used only to pick a reply template."""
    t = set(_TOKEN.findall(fold(text)))
    bn = {"koto", "lagbe", "bochor", "bochhor", "er", "ache", "achhe", "hobe", "joma",
          "taka", "gato", "ei", "kato", "porashona", "bolun", "bolben", "chakri", "debe",
          "amar", "ami", "ki", "gotobochhor", "khoroch", "aason", "ason"}
    hi = {"kitna", "kitni", "kitne", "hai", "hain", "kya", "saal", "pichhle", "pichle",
          "batao", "bataiye", "jama", "padhai", "mein", "lagega", "naukri", "chahiye",
          "kahan", "mujhe", "seatein", "siten", "ka", "ke", "ko"}
    b, h = len(t & bn), len(t & hi)
    # "ki" is shared; Bengali-only markers decide ties.
    if b > h or (b and b == h and t & {"koto", "lagbe", "bochor", "bochhor", "ache", "er"}):
        return "bn-Latn"
    if h:
        return "hi-Latn"
    return "en"
