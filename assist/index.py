"""Chunking, hybrid retrieval (BM25 + dense) with RRF fusion and a metadata re-ranker.

Design choices that matter for this case:

* Tables are chunked one row per chunk, with the document header repeated in
  every row. A fee figure can then never be separated from the college and
  session it belongs to -- the root cause of Incident 1.
* Session year and document status are *hard* filters applied before ranking,
  not soft hints. A superseded or unofficial document is never retrieved.
* The dense side is a character n-gram hashing embedder. It is a stand-in for
  a multilingual model (bge-m3 in production) so the prototype runs on any
  laptop without downloads; it still buys robustness to Romanised spellings
  ("phees", "hostal") because those share n-grams with the canonical word.
"""
from __future__ import annotations

import json
import math
import re
import zlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from .text import fold, tokens

DATA = Path(__file__).resolve().parent.parent / "data"

COLLEGES: dict[str, dict[str, str]] = {
    "GVIMS": {"name": "Ganga Valley Institute of Medical Sciences", "state": "Bihar", "city": "Patna"},
    "SMC": {"name": "Sundarban Medical College", "state": "West Bengal", "city": "Kolkata"},
    "AHMC": {"name": "Aravalli Hills Medical College", "state": "Haryana", "city": "Gurugram"},
    "KCMC": {"name": "Konark Coast Medical College", "state": "Odisha", "city": "Bhubaneswar"},
    "DPIMS": {"name": "Deccan Plateau Institute of Medical Sciences", "state": "Maharashtra", "city": "Pune"},
    "RNMC": {"name": "Rewa Narmada Medical College", "state": "Madhya Pradesh", "city": "Jabalpur"},
}
_TABLE_HEADERS = {"fee head", "item", "quota"}
_STOP = {"the", "is", "a", "an", "of", "for", "at", "in", "what", "how", "to", "and", "does", "do"}


def plain_tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", fold(text)) if t not in _STOP]


@dataclass(frozen=True)
class Doc:
    id: str
    kind: str
    title: str
    lines: tuple[str, ...]
    official: bool
    status: str
    session: str | None = None
    college: str | None = None
    state: str | None = None
    issued: str | None = None
    supersedes: str | None = None
    superseded_by: str | None = None

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


@dataclass(frozen=True)
class Chunk:
    id: str
    doc: Doc
    text: str
    row_label: str | None = None   # e.g. "Annual tuition fee"
    row_value: str | None = None   # e.g. "Rs 12,40,000 per year"


def load_docs(path: Path | None = None) -> list[Doc]:
    raw = json.loads((path or DATA / "corpus.json").read_text(encoding="utf-8-sig"))
    docs = []
    for d in raw["documents"]:
        docs.append(Doc(
            id=d["id"], kind=d["kind"], title=d["title"], lines=tuple(d["lines"]),
            official=d["official"], status=d["status"], session=d.get("session"),
            college=d.get("college"), state=d.get("state"), issued=d.get("issued"),
            supersedes=d.get("supersedes"), superseded_by=d.get("superseded_by")))
    return docs


def chunk_doc(doc: Doc) -> list[Chunk]:
    header = doc.lines[0]
    out = [Chunk(f"{doc.id}#h", doc, header)]
    for i, line in enumerate(doc.lines[1:], start=1):
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.lstrip().startswith("|") and len(cells) == 2:
            if cells[0].lower() in _TABLE_HEADERS:
                continue
            text = f"{header} {cells[0]}: {cells[1]}."
            out.append(Chunk(f"{doc.id}#r{i}", doc, text, cells[0], cells[1]))
        else:
            out.append(Chunk(f"{doc.id}#p{i}", doc, f"{doc.title}. {line}"))
    return out


# ---------------------------------------------------------------- retrievers
class Embedder(Protocol):
    def embed(self, text: str) -> list[float]: ...


class HashingEmbedder:
    """Signed feature hashing of character 3-5 grams, L2-normalised.

    Deterministic (crc32, not Python's salted hash()). 512 dims is plenty for
    a few hundred chunks.
    """

    def __init__(self, dim: int = 512, vocab: set[str] | None = None) -> None:
        self.dim, self.vocab = dim, vocab or set()

    def embed(self, text: str) -> list[float]:
        canon = " ".join(tokens(text, self.vocab))
        vec = [0.0] * self.dim
        for word in canon.split():
            w = f" {word} "
            for n in (3, 4, 5):
                for i in range(len(w) - n + 1):
                    h = zlib.crc32(w[i:i + n].encode())
                    vec[h % self.dim] += 1.0 if (h >> 31) & 1 else -1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self.tf = [Counter(d) for d in docs]
        self.len = [len(d) for d in docs]
        self.avg = sum(self.len) / max(1, len(docs))
        df: Counter[str] = Counter()
        for d in docs:
            df.update(set(d))
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query: list[str]) -> list[float]:
        out = []
        for tf, dl in zip(self.tf, self.len):
            s = 0.0
            for q in query:
                f = tf.get(q)
                if f:
                    s += self.idf[q] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / self.avg))
            out.append(s)
        return out


@dataclass
class Hit:
    chunk: Chunk
    score: float
    bm25_rank: int | None = None
    dense_rank: int | None = None
    why: list[str] = field(default_factory=list)


@dataclass
class Filters:
    session: str | None = None          # hard filter; None = no filter
    official_only: bool = True
    active_only: bool = True


@dataclass
class QueryEntities:
    college: str | None = None
    state: str | None = None
    row_terms: tuple[str, ...] = ()     # words the wanted table row should contain
    kinds: tuple[str, ...] = ()


class Index:
    def __init__(self, docs: list[Doc] | None = None, embedder: Embedder | None = None) -> None:
        self.docs = docs if docs is not None else load_docs()
        self.by_id = {d.id: d for d in self.docs}
        self.chunks = [c for d in self.docs for c in chunk_doc(d)]
        self.chunk_by_id = {c.id: c for c in self.chunks}
        self.vocab = {t for c in self.chunks for t in re.findall(r"[a-z0-9]+", fold(c.text))}
        self._tok = [tokens(c.text, self.vocab) for c in self.chunks]
        self.bm25 = BM25(self._tok)
        # What the pilot had: plain lower-case tokens, no lexicon, no suffix rules.
        self.bm25_plain = BM25([plain_tokens(c.text) for c in self.chunks])
        self.embedder = embedder or HashingEmbedder(vocab=self.vocab)
        self._vec = [self.embedder.embed(c.text) for c in self.chunks]
        self.sessions = sorted({d.session for d in self.docs if d.session})

    @property
    def latest_session(self) -> str:
        return self.sessions[-1]

    # -------------------------------------------------------------- filters
    def _allowed(self, c: Chunk, f: Filters) -> bool:
        d = c.doc
        if f.official_only and not d.official:
            return False
        if f.active_only and d.status != "active":
            return False
        if f.session and d.session and d.session != f.session:
            return False
        return True

    # -------------------------------------------------------------- search
    def search(self, query: str, filters: Filters | None = None, k: int = 10,
               entities: QueryEntities | None = None, use_dense: bool = True,
               use_rerank: bool = True, pool: int = 50, plain: bool = False) -> list[Hit]:
        f = filters or Filters()
        allowed = [i for i, c in enumerate(self.chunks) if self._allowed(c, f)]
        if plain:
            bm = self.bm25_plain.scores(plain_tokens(query))
        else:
            bm = self.bm25.scores(tokens(query, self.vocab))
        bm_order = sorted((i for i in allowed if bm[i] > 0), key=lambda i: -bm[i])[:pool]
        rrf: dict[int, float] = defaultdict(float)
        ranks_b = {i: r for r, i in enumerate(bm_order, start=1)}
        ranks_d: dict[int, int] = {}
        for i, r in ranks_b.items():
            rrf[i] += 1 / (60 + r)
        if use_dense:
            qv = self.embedder.embed(query)
            dense = {i: sum(a * b for a, b in zip(qv, self._vec[i])) for i in allowed}
            d_order = sorted((i for i in allowed if dense[i] > 0.05), key=lambda i: -dense[i])[:pool]
            ranks_d = {i: r for r, i in enumerate(d_order, start=1)}
            for i, r in ranks_d.items():
                rrf[i] += 1 / (60 + r)
        hits = []
        top = 2 / 61 if use_dense else 1 / 61
        for i, s in rrf.items():
            h = Hit(self.chunks[i], s / top, ranks_b.get(i), ranks_d.get(i))
            if use_rerank and entities:
                self._rerank(h, entities)
            hits.append(h)
        hits.sort(key=lambda h: (-h.score, h.chunk.id))
        return hits[:k]

    @staticmethod
    def _rerank(h: Hit, e: QueryEntities) -> None:
        """Metadata-aware re-ranking. Small, explicit, auditable weights."""
        d = h.chunk.doc
        if e.college:
            if d.college == e.college:
                h.score += 0.5; h.why.append("college match")
            elif d.college:
                h.score -= 0.6; h.why.append("other college")
        state = e.state or (COLLEGES[e.college]["state"] if e.college else None)
        if state and d.state:
            if d.state == state:
                h.score += 0.3; h.why.append("state match")
            else:
                h.score -= 0.4; h.why.append("other state")
        if e.kinds and d.kind in e.kinds:
            h.score += 0.2; h.why.append("doc type match")
        if e.row_terms and h.chunk.row_label:
            label = fold(h.chunk.row_label)
            if any(t in label for t in e.row_terms):
                h.score += 0.4; h.why.append("row match")

    def top_docs(self, hits: list[Hit], k: int = 5) -> list[str]:
        seen: list[str] = []
        for h in hits:
            if h.chunk.doc.id not in seen:
                seen.append(h.chunk.doc.id)
            if len(seen) == k:
                break
        return seen
