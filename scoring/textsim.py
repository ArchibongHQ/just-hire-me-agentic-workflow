"""Lexical similarity between a master profile and a job description.

Standard-library TF-IDF cosine. This is honest labelling: it is a
word-overlap measure, not a neural embedding. It needs no downloads
and no heavy dependencies, and its top shared terms make the score
explainable. Callers should present it as "text similarity", never
as semantic understanding.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Iterable, Optional

STOPWORDS = {
    "the", "and", "for", "with", "you", "your", "our", "are", "will",
    "this", "that", "have", "has", "from", "who", "what", "work",
    "working", "team", "role", "job", "experience", "years", "year",
    "ability", "skills", "skill", "strong", "including", "etc",
    "into", "across", "within", "about", "their", "they", "them",
    "all", "any", "can", "may", "must", "should", "would", "also",
    "more", "other", "new", "using", "use", "used", "well", "day",
    "join", "help", "build", "building", "drive", "ensure", "support",
    "looking", "candidate", "ideal", "opportunity", "company",
    "business", "based", "remote", "full", "time", "part",
}

_TOKEN_RE = re.compile(r"[a-z][a-z0-9+#.-]{1,30}")


def tokenize(text: str) -> list[str]:
    tokens = []
    for token in _TOKEN_RE.findall((text or "").lower()):
        token = token.strip(".-")
        if len(token) >= 2 and token not in STOPWORDS:
            tokens.append(token)
    return tokens


def _tfidf_vector(tokens: list[str], idf: dict) -> dict:
    counts = Counter(tokens)
    total = sum(counts.values()) or 1
    return {term: (count / total) * idf.get(term, 1.0)
            for term, count in counts.items()}


def tfidf_cosine(text_a: str, text_b: str,
                 corpus: Optional[Iterable[str]] = None) -> dict:
    """Cosine similarity 0-1 plus the top shared terms.

    ``corpus`` (extra documents, e.g. other job descriptions) sharpens
    the inverse-document-frequency weights; without it the two texts
    are the corpus, which still down-weights words both share with
    everything.
    """
    docs = [text_a or "", text_b or ""] + list(corpus or [])
    token_docs = [tokenize(doc) for doc in docs]
    if not token_docs[0] or not token_docs[1]:
        return {"similarity": 0.0, "score": 0.0, "shared_terms": [],
                "method": "tfidf_cosine_lexical",
                "detail": "one side has no usable text"}
    n = len(token_docs)
    doc_freq: Counter = Counter()
    for tokens in token_docs:
        doc_freq.update(set(tokens))
    idf = {term: math.log((1 + n) / (1 + df)) + 1.0
           for term, df in doc_freq.items()}
    vec_a = _tfidf_vector(token_docs[0], idf)
    vec_b = _tfidf_vector(token_docs[1], idf)
    shared = set(vec_a) & set(vec_b)
    dot = sum(vec_a[t] * vec_b[t] for t in shared)
    norm = math.sqrt(sum(v * v for v in vec_a.values())) * \
        math.sqrt(sum(v * v for v in vec_b.values()))
    similarity = dot / norm if norm else 0.0
    ranked = sorted(shared, key=lambda t: vec_a[t] * vec_b[t],
                    reverse=True)
    return {"similarity": round(similarity, 4),
            "score": round(similarity * 100, 1),
            "shared_terms": ranked[:15],
            "method": "tfidf_cosine_lexical",
            "detail": "word-overlap similarity, not a neural embedding"}


def semantic_similarity(master_text: str, jd_text: str,
                        corpus: Optional[Iterable[str]] = None) -> dict:
    """Alias with the honest method label kept in the result."""
    return tfidf_cosine(master_text, jd_text, corpus)
