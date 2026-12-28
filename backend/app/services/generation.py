"""Answer generation through NeMo Guardrails (input rails -> LLM -> output rails)."""
import logging
from dataclasses import dataclass
from functools import lru_cache
from typing import List, Optional, Tuple

from app.services import pii
from app.services.vectorstore import RetrievedChunk
from app.settings import get_settings

log = logging.getLogger(__name__)

NOT_FOUND = "I cannot find this information in your accessible documents."

# rail name -> reason reported to clients / audit
RAIL_REASONS = {
    "check pii input": "pii_input",
    "check prompt injection": "unsafe_input",
    "self check input": "unsafe_input",
    "check groundedness": "ungrounded_answer",
    "self check output": "unsafe_output",
}
# fallback when rail metadata is unavailable: detect by the canned bot message
MESSAGE_REASONS = (
    ("cannot process that request", "unsafe_input"),
    ("personal or sensitive information", "pii_input"),
    ("could not verify that answer", "ungrounded_answer"),
    ("i'm sorry, i can't respond to that", "unsafe_input"),
)


@dataclass
class GenerationResult:
    answer: str
    guardrail_reason: Optional[str]

    @property
    def guardrail_triggered(self) -> bool:
        return self.guardrail_reason is not None

    @property
    def is_not_found(self) -> bool:
        return "cannot find this information" in self.answer.lower()


@lru_cache
def get_rails():
    from nemoguardrails import LLMRails, RailsConfig

    s = get_settings()
    config = RailsConfig.from_path(str(s.config_dir))
    for m in config.models:
        if m.type == "main":
            m.model = s.llm_model
            m.parameters = {**(m.parameters or {}), "base_url": f"{s.ollama_url.rstrip('/')}/v1"}
    return LLMRails(config)


def build_context(chunks: List[RetrievedChunk], max_chars: int) -> Tuple[str, List[RetrievedChunk]]:
    """Numbered, labelled context within a character budget; returns (text, chunks actually used)."""
    parts, used, total = [], [], 0
    for i, c in enumerate(chunks, start=1):
        where = c.title + (f", p.{c.page}" if c.page else "") + (f", {c.section_path}" if c.section_path else "")
        block = f"[{i}] ({where})\n{c.text}"
        if used and total + len(block) > max_chars:
            break
        parts.append(block)
        used.append(c)
        total += len(block)
    return "\n\n---\n\n".join(parts), used


def _reason_from_log(res) -> Optional[str]:
    log_info = getattr(res, "log", None)
    for rail in getattr(log_info, "activated_rails", None) or []:
        if getattr(rail, "stop", False) and getattr(rail, "type", "") in ("input", "output"):
            return RAIL_REASONS.get(getattr(rail, "name", ""), "guardrail")
    return None


def _reason_from_text(answer: str) -> Optional[str]:
    low = answer.lower()
    for fragment, reason in MESSAGE_REASONS:
        if fragment in low:
            return reason
    return None


async def generate(question: str, context_text: str) -> GenerationResult:
    from nemoguardrails.rails.llm.options import GenerationLogOptions, GenerationOptions

    s = get_settings()
    res = await get_rails().generate_async(
        messages=[
            {"role": "context", "content": {"relevant_chunks": context_text}},
            {"role": "user", "content": question},
        ],
        options=GenerationOptions(log=GenerationLogOptions(activated_rails=True)),
    )
    response = getattr(res, "response", res)
    if isinstance(response, list):
        response = response[0] if response else {}
    answer = (response.get("content", "") if isinstance(response, dict) else str(response)).strip()

    reason = _reason_from_log(res) or _reason_from_text(answer)
    if reason is None and s.mask_pii_in_output:
        answer = pii.mask(answer)
    return GenerationResult(answer=answer, guardrail_reason=reason)
