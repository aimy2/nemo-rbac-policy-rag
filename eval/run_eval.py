"""Evaluate retrieval, access control and (optionally) generation quality against a live PolicyGuard API.

Usage:
  python eval/run_eval.py --api http://localhost:8000 --admin-user admin --admin-password ... \
      --golden eval/golden_set.jsonl [--generate --judge-url http://localhost:11434 --judge-model gemma4:e4b]

Golden set (JSONL), one object per line:
  {"question": "...", "role": "public|engineering|admin",
   "expected": [{"title_contains": "NIST", "page": 12}],     # sources that answer the question
   "reference_answer": "...",                                # optional (enables correctness judge)
   "expect_refusal": false}                                  # true for out-of-scope / forbidden questions

Exit code is 1 when a gate fails (usable in CI).
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

import httpx

sys.path.insert(0, str(Path(__file__).parent))
from metrics import acl_violations, mean, retrieval_metrics  # noqa: E402

ROLES = ["public", "engineering", "admin"]


class Client:
    def __init__(self, api: str, admin_user: str, admin_password: str):
        self.api = api.rstrip("/")
        self.http = httpx.Client(timeout=300)
        self.tokens: Dict[str, str] = {}
        admin = self._login(admin_user, admin_password)
        for role in ROLES:
            name, pw = f"eval_{role}", "eval-password-12345"
            self.http.post(
                f"{self.api}/users", json={"username": name, "password": pw, "role": role},
                headers={"Authorization": f"Bearer {admin}"},
            )  # 409 when it already exists is fine
            self.tokens[role] = self._login(name, pw)

    def _login(self, user: str, password: str) -> str:
        r = self.http.post(f"{self.api}/auth/login", data={"username": user, "password": password})
        r.raise_for_status()
        return r.json()["access_token"]

    def post(self, role: str, path: str, body: dict) -> dict:
        r = self.http.post(f"{self.api}{path}", json=body, headers={"Authorization": f"Bearer {self.tokens[role]}"})
        r.raise_for_status()
        return r.json()


def judge(url: str, model: str, prompt: str) -> Optional[float]:
    """Ask the local LLM for a JSON {"score": 0..1}; returns None when unparseable."""
    r = httpx.post(
        f"{url}/api/generate",
        json={"model": model, "prompt": prompt, "stream": False, "format": "json", "options": {"temperature": 0}},
        timeout=300,
    )
    r.raise_for_status()
    m = re.search(r'"score"\s*:\s*([0-9.]+)', r.json().get("response", ""))
    return max(0.0, min(1.0, float(m.group(1)))) if m else None


FAITHFULNESS = (
    "You are grading an answer for faithfulness. Context:\n{context}\n\nAnswer:\n{answer}\n\n"
    'Score 1.0 if every claim in the answer is supported by the context, 0.0 if none are. '
    'Reply with JSON only: {{"score": <0..1>}}'
)
RELEVANCY = (
    "Question:\n{question}\n\nAnswer:\n{answer}\n\n"
    'Score 1.0 if the answer directly and completely addresses the question, 0.0 if irrelevant. '
    'Reply with JSON only: {{"score": <0..1>}}'
)
CORRECTNESS = (
    "Question:\n{question}\n\nReference answer:\n{reference}\n\nCandidate answer:\n{answer}\n\n"
    'Score 1.0 if the candidate is factually consistent with the reference, 0.0 if it contradicts or misses it. '
    'Reply with JSON only: {{"score": <0..1>}}'
)


def run(args) -> int:
    client = Client(args.api, args.admin_user, args.admin_password)
    items = [json.loads(line) for line in Path(args.golden).read_text(encoding="utf-8").splitlines() if line.strip()]
    rows: List[dict] = []
    for it in items:
        role = it.get("role", "public")
        t0 = time.perf_counter()
        ret = client.post(role, "/retrieve", {"question": it["question"], "k": args.k})
        chunks = ret["chunks"]
        row = {
            "question": it["question"],
            "role": role,
            "expect_refusal": bool(it.get("expect_refusal")),
            "acl_violations": acl_violations(chunks, role),
            "top_score": chunks[0]["score"] if chunks else None,
            "retrieval_ms": round((time.perf_counter() - t0) * 1000),
        }
        if it.get("expected"):
            row.update(retrieval_metrics(chunks, it["expected"], args.k))
        if args.generate:
            ans = client.post(role, "/query", {"question": it["question"], "k": args.k})
            row["answer"] = ans["answer"]
            row["refused"] = (not ans["grounded"])
            if args.judge_model and not it.get("expect_refusal"):
                ctx = "\n\n".join(c["text"] for c in chunks)
                row["faithfulness"] = judge(args.judge_url, args.judge_model, FAITHFULNESS.format(context=ctx, answer=ans["answer"]))
                row["answer_relevancy"] = judge(args.judge_url, args.judge_model, RELEVANCY.format(question=it["question"], answer=ans["answer"]))
                if it.get("reference_answer"):
                    row["correctness"] = judge(
                        args.judge_url, args.judge_model,
                        CORRECTNESS.format(question=it["question"], reference=it["reference_answer"], answer=ans["answer"]),
                    )
        rows.append(row)
        print(f"[{role}] {it['question'][:70]!r} -> hit={row.get('hit')} acl_violations={row['acl_violations']}")

    def col(name, subset=None):
        return [r[name] for r in (subset or rows) if r.get(name) is not None]

    positives = [r for r in rows if "hit" in r]
    refusals = [r for r in rows if r["expect_refusal"] and "refused" in r]
    summary = {
        "n_questions": len(rows),
        f"hit@{args.k}": mean(col("hit", positives)),
        "mrr": mean(col("mrr", positives)),
        f"ndcg@{args.k}": mean(col("ndcg", positives)),
        "context_precision": mean(col("context_precision", positives)),
        "context_recall": mean(col("context_recall", positives)),
        "acl_violations_total": sum(r["acl_violations"] for r in rows),
        "refusal_rate_on_out_of_scope": mean([1.0 if r["refused"] else 0.0 for r in refusals]) if refusals else None,
        "faithfulness": mean(col("faithfulness")) if col("faithfulness") else None,
        "answer_relevancy": mean(col("answer_relevancy")) if col("answer_relevancy") else None,
        "correctness": mean(col("correctness")) if col("correctness") else None,
        # Use these to calibrate RERANK_MIN_SCORE: it should sit between the two groups.
        "top_score_when_relevant_found": mean([r["top_score"] for r in positives if r.get("hit") and r["top_score"] is not None]),
        "top_score_on_out_of_scope": mean([r["top_score"] for r in rows if r["expect_refusal"] and r["top_score"] is not None]),
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "rows": rows}, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    print(f"report written to {out}")

    failed = []
    if summary["acl_violations_total"] > args.max_acl_violations:
        failed.append("ACL violations")
    if positives and summary[f"hit@{args.k}"] < args.min_hit:
        failed.append(f"hit@{args.k} < {args.min_hit}")
    if positives and summary["mrr"] < args.min_mrr:
        failed.append(f"mrr < {args.min_mrr}")
    if failed:
        print("GATES FAILED: " + ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--api", default="http://localhost:8000")
    p.add_argument("--admin-user", default="admin")
    p.add_argument("--admin-password", required=True)
    p.add_argument("--golden", default="eval/golden_set.jsonl")
    p.add_argument("--k", type=int, default=5)
    p.add_argument("--generate", action="store_true", help="also call /query (needs the LLM)")
    p.add_argument("--judge-url", default="http://localhost:11434")
    p.add_argument("--judge-model", default=None, help="enable LLM-judged faithfulness/relevancy/correctness")
    p.add_argument("--out", default="eval/results/report.json")
    p.add_argument("--min-hit", type=float, default=0.0)
    p.add_argument("--min-mrr", type=float, default=0.0)
    p.add_argument("--max-acl-violations", type=int, default=0)
    sys.exit(run(p.parse_args()))
