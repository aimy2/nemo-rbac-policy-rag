import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pytest  # noqa: E402
from metrics import acl_violations, is_relevant, retrieval_metrics  # noqa: E402

EXP = [{"title_contains": "NIST", "page": 3}]


def c(title, page, level="public"):
    return {"title": title, "page": page, "access_level": level}


def test_is_relevant_title_and_page():
    assert is_relevant(c("NIST AI RMF", 3), EXP)
    assert not is_relevant(c("NIST AI RMF", 4), EXP)
    assert not is_relevant(c("Other", 3), EXP)


def test_retrieval_metrics_rank_two():
    m = retrieval_metrics([c("x", 1), c("NIST", 3), c("y", 2)], EXP, k=3)
    assert m["hit"] == 1.0 and m["mrr"] == 0.5
    assert m["context_precision"] == pytest.approx(1 / 3)
    assert m["context_recall"] == 1.0
    assert 0 < m["ndcg"] < 1


def test_retrieval_metrics_miss():
    m = retrieval_metrics([c("x", 1)], EXP, k=3)
    assert m["hit"] == 0.0 and m["mrr"] == 0.0 and m["ndcg"] == 0.0


def test_acl_violations():
    assert acl_violations([c("a", 1, "public"), c("b", 1, "admin")], "engineering") == 1
    assert acl_violations([c("a", 1, "admin")], "admin") == 0
