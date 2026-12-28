"""Optional query rewriting for short / under-specified questions (local LLM)."""
import logging

import httpx

from app.settings import get_settings

log = logging.getLogger(__name__)

_PROMPT = (
    "Rewrite the user's question as a single, self-contained search query for a corporate policy "
    "document collection. Expand abbreviations and add obvious keywords. Output ONLY the query.\n\n"
    "Question: {q}\nQuery:"
)


def maybe_rewrite(question: str) -> str:
    s = get_settings()
    if not s.enable_query_rewrite or len(question.split()) > s.rewrite_max_words:
        return question
    try:
        r = httpx.post(
            f"{s.ollama_url}/api/generate",
            json={
                "model": s.llm_model,
                "prompt": _PROMPT.format(q=question),
                "stream": False,
                "options": {"temperature": 0, "num_predict": 48},
            },
            timeout=s.llm_timeout_s,
        )
        r.raise_for_status()
        rewritten = r.json().get("response", "").strip().strip('"')
        return rewritten if 3 <= len(rewritten) <= 300 else question
    except Exception:
        log.warning("query rewrite failed; using original question", exc_info=True)
        return question
