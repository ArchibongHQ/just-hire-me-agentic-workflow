"""Optional local MiniLM embeddings for profile to job similarity.

Off by default. The TF-IDF measure in textsim.py stays the default
because it needs no downloads and explains itself with shared terms.
This module is for users who install onnxruntime and download the
all-MiniLM-L6-v2 ONNX model plus its tokenizer.json (about 90 MB,
Apache-2.0, from sentence-transformers on Hugging Face). Nothing is
downloaded by this code and no text leaves the machine.

Benchmark on 1,424 real Greenhouse postings, 18 Dec 2026, is in
docs/EMBEDDINGS-BENCHMARK.md. Read it before turning this on.
"""

from __future__ import annotations

import json
import math
import re
import unicodedata

MAX_TOKENS = 256
_WORD_RE = re.compile(r"[a-z0-9]+|[^\sa-z0-9]")


def load_vocab(tokenizer_json_path: str) -> dict:
    with open(tokenizer_json_path, encoding="utf-8") as fh:
        data = json.load(fh)
    return data["model"]["vocab"]


def wordpiece_tokenize(text: str, vocab: dict,
                       max_tokens: int = MAX_TOKENS) -> list[int]:
    """BERT WordPiece ids with [CLS] and [SEP], truncated to max_tokens."""
    cleaned = unicodedata.normalize("NFKD", text or "")
    cleaned = "".join(c for c in cleaned if not unicodedata.combining(c))
    ids = [vocab["[CLS]"]]
    for word in _WORD_RE.findall(cleaned.lower()):
        if len(word) > 100:
            ids.append(vocab["[UNK]"])
            continue
        start, pieces = 0, []
        while start < len(word):
            end, found = len(word), None
            while end > start:
                piece = word[start:end]
                if start > 0:
                    piece = "##" + piece
                if piece in vocab:
                    found = vocab[piece]
                    break
                end -= 1
            if found is None:
                pieces = [vocab["[UNK]"]]
                break
            pieces.append(found)
            start = end
        ids.extend(pieces)
        if len(ids) >= max_tokens - 1:
            break
    ids = ids[:max_tokens - 1]
    ids.append(vocab["[SEP]"])
    return ids


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


class MiniLMEmbedder:
    """Mean-pooled, L2-normalised all-MiniLM-L6-v2 vectors, local ONNX."""

    def __init__(self, model_path: str, tokenizer_json_path: str,
                 max_tokens: int = MAX_TOKENS):
        self._max_tokens = max_tokens
        try:
            import onnxruntime
        except ImportError as exc:
            raise RuntimeError(
                "MiniLM embeddings need onnxruntime: "
                "pip install onnxruntime. TF-IDF stays the default."
            ) from exc
        self._vocab = load_vocab(tokenizer_json_path)
        self._session = onnxruntime.InferenceSession(
            model_path, providers=["CPUExecutionProvider"])
        self._inputs = {i.name for i in self._session.get_inputs()}

    def embed(self, texts: list[str]) -> list[list[float]]:
        import numpy as np

        encoded = [wordpiece_tokenize(t, self._vocab, self._max_tokens)
                   for t in texts]
        order = sorted(range(len(encoded)), key=lambda i: len(encoded[i]))
        vectors = [None] * len(texts)
        for i in range(0, len(order), 32):
            idx = order[i:i + 32]
            batch = [encoded[j] for j in idx]
            width = max(len(ids) for ids in batch)
            input_ids = np.zeros((len(batch), width), dtype=np.int64)
            mask = np.zeros((len(batch), width), dtype=np.int64)
            for row, ids in enumerate(batch):
                input_ids[row, :len(ids)] = ids
                mask[row, :len(ids)] = 1
            feed = {"input_ids": input_ids, "attention_mask": mask}
            if "token_type_ids" in self._inputs:
                feed["token_type_ids"] = np.zeros_like(input_ids)
            hidden = self._session.run(None, feed)[0]
            weights = mask[:, :, None].astype(np.float32)
            pooled = (hidden * weights).sum(1) / weights.sum(1)
            pooled = pooled / np.linalg.norm(pooled, axis=1, keepdims=True)
            for j, vec in zip(idx, pooled.tolist()):
                vectors[j] = vec
        return vectors

    def similarity(self, master_text: str, jd_text: str) -> dict:
        """Same result shape as textsim.tfidf_cosine."""
        if not (master_text or "").strip() or not (jd_text or "").strip():
            return {"similarity": 0.0, "score": 0.0, "shared_terms": [],
                    "method": "minilm_onnx",
                    "detail": "one side has no usable text"}
        a, b = self.embed([master_text, jd_text[:4000]])
        sim = max(0.0, cosine(a, b))
        return {"similarity": round(sim, 4),
                "score": round(sim * 100, 1),
                "shared_terms": [],
                "method": "minilm_onnx",
                "detail": "local MiniLM embedding cosine, no shared terms"}
