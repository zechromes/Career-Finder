"""Optional local cross-encoder rerank between hybrid retrieval and the shortlist cut.

The model runs on CPU through onnxruntime (installed with Chroma), so profile and
posting text never leave the machine. The weights download once from Hugging Face.
"""

import os
from functools import lru_cache
from backend.observability import stage
from backend.search.matching.ranking import reciprocal_rank_fusion

MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"
# Matches the Automatic shortlist's evaluate-everything limit; later postings keep their place.
LIMIT = 200


def enabled():
    """On unless RERANKER=off."""
    return os.getenv("RERANKER", "on").strip().lower() != "off"


@lru_cache(maxsize=1)
def _model():
    """Load the tokenizer and model once per process (downloaded on first use)."""
    import onnxruntime
    from huggingface_hub import hf_hub_download
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(hf_hub_download(MODEL, "tokenizer.json"))
    # 512 tokens per pair: the longer of profile and posting is trimmed first.
    tokenizer.enable_truncation(512)
    tokenizer.enable_padding()
    session = onnxruntime.InferenceSession(
        hf_hub_download(MODEL, "onnx/model.onnx"), providers=["CPUExecutionProvider"]
    )
    return tokenizer, session


def scores(query, texts, batch=32):
    """Relevance logit for each (query, text) pair; higher is more relevant."""
    import numpy

    tokenizer, session = _model()
    result = []
    # Score 32 pairs at a time: tokenize, pack into number arrays, run the model.
    for start in range(0, len(texts), batch):
        pairs = tokenizer.encode_batch([(query, text) for text in texts[start : start + batch]])
        feed = {
            name: numpy.array([getattr(pair, field) for pair in pairs], dtype=numpy.int64)
            for name, field in (
                ("input_ids", "ids"),
                ("attention_mask", "attention_mask"),
                ("token_type_ids", "type_ids"),
            )
        }
        result.extend(session.run(None, feed)[0][:, 0].tolist())
    return result


def fuse(items, relevance, weight=1.0):
    """Fuse the incoming order with the order of `relevance` (one score per item in
    items[:LIMIT]) using weighted RRF. Fusing, rather than replacing, means a poor
    model can only nudge the order."""
    # Only the first LIMIT items are reranked; the rest stay where they are.
    head, tail = items[:LIMIT], items[LIMIT:]
    model_order = sorted(range(len(head)), key=lambda index: -relevance[index])
    fused = reciprocal_rank_fusion(
        [list(range(len(head))), model_order], len(head), weights=[1.0, weight]
    )
    return [head[index] for index in fused] + tail


@stage("jobs.rerank")
def rerank(query, items, text, weight=1.0):
    """Reorder `items` by how well each one's text (from `text(item)`) fits `query`."""
    if len(items) < 2:
        return list(items)
    return fuse(items, scores(query, [text(item) for item in items[:LIMIT]]), weight)
