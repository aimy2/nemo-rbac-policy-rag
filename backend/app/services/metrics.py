from contextlib import contextmanager
from time import perf_counter
from typing import Dict, Optional

from prometheus_client import Counter, Histogram

STAGE_LATENCY = Histogram(
    "policyguard_stage_seconds",
    "Latency of pipeline stages",
    ["stage"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60, 120),
)
QUERIES = Counter("policyguard_queries_total", "Queries by outcome", ["outcome"])
GUARDRAIL_TRIGGERS = Counter("policyguard_guardrail_triggers_total", "Guardrail triggers", ["reason"])
UPLOADS = Counter("policyguard_uploads_total", "Document uploads accepted")
RETRIEVED_CHUNKS = Histogram(
    "policyguard_retrieved_chunks", "Chunks passed to the LLM", buckets=(0, 1, 2, 3, 5, 8, 13)
)


@contextmanager
def timed(stage: str, bag: Optional[Dict[str, float]] = None):
    start = perf_counter()
    try:
        yield
    finally:
        elapsed = perf_counter() - start
        STAGE_LATENCY.labels(stage=stage).observe(elapsed)
        if bag is not None:
            bag[stage] = round(elapsed * 1000, 1)
