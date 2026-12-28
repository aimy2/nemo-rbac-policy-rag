"""Pure metric functions for the evaluation harness (no network)."""
import math
from typing import Dict, List, Sequence

ROLE_LEVELS = {
    "public": {"public"},
    "engineering": {"public", "engineering"},
    "admin": {"public", "engineering", "admin"},
}


def is_relevant(chunk: dict, expected: Sequence[dict]) -> bool:
    """A chunk is relevant if it matches any expected source.

    expected item: {"title_contains": str, "page": int (optional)}
    """
    title = (chunk.get("title") or "").lower()
    for e in expected:
        if e["title_contains"].lower() not in title:
            continue
        if "page" in e and chunk.get("page") != e["page"]:
            continue
        return True
    return False


def retrieval_metrics(chunks: List[dict], expected: Sequence[dict], k: int) -> Dict[str, float]:
    top = chunks[:k]
    rel = [1 if is_relevant(c, expected) else 0 for c in top]
    hit = 1.0 if any(rel) else 0.0
    rr = next((1.0 / (i + 1) for i, r in enumerate(rel) if r), 0.0)
    dcg = sum(r / math.log2(i + 2) for i, r in enumerate(rel))
    n_ideal = min(k, max(sum(rel), len(expected)))
    ideal = sum(1 / math.log2(i + 2) for i in range(n_ideal))
    ndcg = dcg / ideal if ideal else 0.0
    precision = sum(rel) / len(top) if top else 0.0
    found = sum(1 for e in expected if any(is_relevant(c, [e]) for c in top))
    recall = found / len(expected) if expected else 0.0
    return {"hit": hit, "mrr": rr, "ndcg": ndcg, "context_precision": precision, "context_recall": recall}


def acl_violations(chunks: List[dict], role: str) -> int:
    allowed = ROLE_LEVELS[role]
    return sum(1 for c in chunks if c.get("access_level") not in allowed)


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0
