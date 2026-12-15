"""
Hybrid Lexical (BM25) + Subword Character/Word N-Gram Embedding Retrieval.
Supports English, colloquial paraphrases without exact ministry acronyms, and Hindi/Tamil Unicode tokens.
Falls back cleanly to pure-Python Okapi BM25 if `rank_bm25` is not installed.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from functools import lru_cache

from .schemas import Authority
from . import kb

try:
    from rank_bm25 import BM25Okapi as _BM25Impl
except ImportError:  # pragma: no cover - lightweight fallback
    class _BM25Impl:  # type: ignore[no-redef]
        def __init__(self, corpus: list[list[str]], k1: float = 1.5, b: float = 0.75):
            self.k1, self.b = k1, b
            self.corpus = corpus
            self.doc_lens = [len(d) for d in corpus]
            self.avgdl = sum(self.doc_lens) / max(len(corpus), 1)
            self.freqs = [Counter(d) for d in corpus]
            df: Counter[str] = Counter()
            for c in self.freqs:
                for w in c:
                    df[w] += 1
            n = len(corpus)
            self.idf = {w: math.log(1.0 + (n - f + 0.5) / (f + 0.5)) for w, f in df.items()}

        def get_scores(self, query_tokens: list[str]) -> list[float]:
            out = []
            for idx, freqs in enumerate(self.freqs):
                dl = self.doc_lens[idx]
                s = 0.0
                for w in query_tokens:
                    if w not in freqs:
                        continue
                    tf = freqs[w]
                    denom = tf + self.k1 * (1.0 - self.b + self.b * (dl / max(self.avgdl, 1e-6)))
                    s += self.idf.get(w, 0.0) * (tf * (self.k1 + 1.0)) / denom
                out.append(s)
            return out


# Unicode-aware word tokenizer supporting Latin + Devanagari + Tamil scripts
_WORD_RE = re.compile(r"[\w\u0900-\u097F\u0B80-\u0BFF]+", flags=re.UNICODE)

# Semantic synonym expansion bridges everyday citizen vocabulary to statutory departments
_SYNONYMS = {
    "payslip": "pf epfo provident salary",
    "employer": "pf epfo labour provident",
    "company": "pf epfo",
    "fastag": "nhai highway toll plaza",
    "windshield": "nhai toll",
    "aadhar": "aadhaar uidai biometric",
    "fingerprint": "aadhaar uidai biometric",
    "potholes": "road pothole corporation",
    "tap": "water supply cmwssb",
    "drain": "sewage stormwater drainage",
    "outage": "electricity power cut tnpdcl",
    "voltage": "electricity transformer tnpdcl",
    "marksheet": "cbse exam result certificate",
    "degree": "university ugc certificate",
    "scholarship": "ugc education fellowship",
    "atm": "bank psu rbi account",
    "ombudsman": "bank psu rbi",
    "parcel": "post speed postal",
    "courier": "post speed parcel",
}


def tokens(text: str) -> list[str]:
    low = text.lower()
    base = [w for w in _WORD_RE.findall(low) if len(w) >= 2]
    expanded = list(base)
    for w in base:
        if w in _SYNONYMS:
            expanded.extend(_SYNONYMS[w].split())
    return expanded


def _subword_ngrams(text: str) -> Counter[str]:
    """Word unigrams + character 3/4-grams for dense cosine similarity over morphological variants."""
    toks = tokens(text)
    bag: Counter[str] = Counter()
    for w in toks:
        bag[f"w:{w}"] += 1.5
        if len(w) >= 4:
            for i in range(len(w) - 2):
                bag[f"c3:{w[i:i+3]}"] += 0.5
        if len(w) >= 5:
            for i in range(len(w) - 3):
                bag[f"c4:{w[i:i+4]}"] += 0.7
    return bag


@lru_cache
def _authority_index():
    """Precompute both Okapi BM25 and IDF-weighted subword embedding vectors over all authorities."""
    auths = list(kb.authorities().values())
    raw_texts = [
        f"{a.name} {a.category} {' '.join(a.keywords)} {a.notes}" for a in auths
    ]
    bm = _BM25Impl([tokens(t) for t in raw_texts])

    bags = [_subword_ngrams(t) for t in raw_texts]
    df: Counter[str] = Counter()
    for b in bags:
        for k in b:
            df[k] += 1
    n = max(len(auths), 1)
    idf = {k: math.log((1.0 + n) / (1.0 + v)) + 1.0 for k, v in df.items()}

    vecs: dict[str, dict[str, float]] = {}
    for a, b in zip(auths, bags):
        v = {k: val * idf[k] for k, val in b.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vecs[a.id] = {k: x / norm for k, x in v.items()}

    return bm, [a.id for a in auths], idf, vecs


def _cosine_sparse(q_bag: Counter[str], idf: dict[str, float], doc_vec: dict[str, float]) -> float:
    q_vec = {k: val * idf.get(k, 1.0) for k, val in q_bag.items() if k in idf}
    q_norm = math.sqrt(sum(x * x for x in q_vec.values()))
    if q_norm <= 1e-8:
        return 0.0
    dot = sum((val / q_norm) * doc_vec[k] for k, val in q_vec.items() if k in doc_vec)
    return float(dot)


@lru_cache
def _legacy_ascii_bm25():
    auths = list(kb.authorities().values())
    ascii_re = re.compile(r"[a-z0-9]+")
    docs = [ascii_re.findall(f"{a.name} {a.category} {' '.join(k for k in a.keywords if k.isascii())}".lower()) for a in auths]
    return _BM25Impl(docs), [a.id for a in auths]


def rank_authorities_bm25_only(query: str, candidates: list[Authority], k: int = 5):
    """Pre-upgrade ASCII lexical-only BM25 baseline (no subword embeddings, synonyms, or Indic tokens)."""
    if not candidates:
        return []
    bm, ids = _legacy_ascii_bm25()
    raw_words = re.findall(r"[a-z0-9]+", query.lower())
    scores = dict(zip(ids, bm.get_scores(raw_words)))
    return sorted(((a, float(scores.get(a.id, 0.0))) for a in candidates), key=lambda t: t[1], reverse=True)[:k]


def rank_authorities(query: str, candidates: list[Authority], k: int = 5):
    """Hybrid BM25 + Subword TF-IDF Cosine Router. Returns [(Authority, blended_score)] best first."""
    if not candidates:
        return []
    bm, ids, idf, vecs = _authority_index()
    bm_raw = dict(zip(ids, bm.get_scores(tokens(query))))
    max_bm = max((bm_raw.get(a.id, 0.0) for a in candidates), default=0.0)

    q_bag = _subword_ngrams(query)
    scored: list[tuple[Authority, float]] = []
    for a in candidates:
        b_norm = (bm_raw.get(a.id, 0.0) / max_bm) if max_bm > 1e-8 else 0.0
        cos = _cosine_sparse(q_bag, idf, vecs[a.id])
        blended = (0.58 * b_norm) + (0.42 * cos) if (b_norm > 0 or cos > 0.08) else 0.0
        scored.append((a, round(blended, 4)))

    scored.sort(key=lambda t: t[1], reverse=True)
    return scored[:k]


def margin(ranked) -> float:
    if not ranked or ranked[0][1] <= 0:
        return 0.0
    if len(ranked) == 1:
        return 1.0
    return (ranked[0][1] - ranked[1][1]) / ranked[0][1]


@lru_cache
def _playbook_vectors():
    pbs = list(kb.playbooks().values())
    bags = [
        _subword_ngrams(f"{p['title']} {p['topic']} {' '.join(p['triggers'])} {' '.join(p['questions'])}")
        for p in pbs
    ]
    df: Counter[str] = Counter()
    for b in bags:
        for k in b:
            df[k] += 1
    n = max(len(pbs), 1)
    idf = {k: math.log((1.0 + n) / (1.0 + v)) + 1.0 for k, v in df.items()}
    vecs = {}
    for p, b in zip(pbs, bags):
        v = {k: val * idf[k] for k, val in b.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vecs[p["id"]] = {k: x / norm for k, x in v.items()}
    return idf, vecs


def match_playbook(text: str):
    """
    Hybrid keyword-trigger + subword embedding playbook matcher.
    Returns (playbook | None, effective_hits) where effective_hits >= 2 denotes a high-confidence L0 match.
    """
    low = text.lower().strip()
    if not low:
        return None, 0

    best_pb, best_key = None, (0, 0)
    for pb in kb.playbooks().values():
        hit_phrases = [
            t for t in pb["triggers"]
            if (t in low if any(ord(ch) > 127 for ch in t) else re.search(rf"\b{re.escape(t)}\b", low))
        ]
        key = (len(hit_phrases), sum(len(t) for t in hit_phrases))
        if key > best_key:
            best_pb, best_key = pb, key

    if best_key[0] >= 2:
        return best_pb, best_key[0]

    # Semantic subword fallback when colloquial/multilingual phrasing misses literal 2-keyword triggers
    idf, vecs = _playbook_vectors()
    q_bag = _subword_ngrams(low)
    sims = sorted(
        ((pb, _cosine_sparse(q_bag, idf, vecs[pb["id"]])) for pb in kb.playbooks().values()),
        key=lambda t: t[1],
        reverse=True,
    )
    if sims and sims[0][1] >= 0.27:
        second = sims[1][1] if len(sims) > 1 else 0.0
        if (sims[0][1] - second) >= 0.05:
            return sims[0][0], 2
    if best_key[0] == 1:
        return best_pb, 1
    if sims and sims[0][1] >= 0.19:
        return sims[0][0], 1
    return None, 0
