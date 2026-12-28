"""Cheap, deterministic groundedness heuristic: share of the answer's content words found in the context."""
import re

_STOP = frozenset(
    """a an the and or but if then else of to in on at by for with from as is are was were be been being
    it its this that these those there here which who whom whose what when where why how not no nor can
    could should would may might must shall will do does did done have has had having i you he she we they
    them their our your his her also than so such into over under about between per any all each other
    more most some only own same very just""".split()
)

NOT_FOUND_MARKER = "cannot find this information"


def content_words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]{3,}", text.lower()) if w not in _STOP}


def overlap_score(answer: str, context: str) -> float:
    words = content_words(answer)
    if not words:
        return 1.0
    return len(words & content_words(context)) / len(words)


def is_grounded(answer: str, context: str, threshold: float) -> bool:
    if NOT_FOUND_MARKER in answer.lower():
        return True  # an explicit "not found" is always faithful
    if not context.strip():
        return False
    return overlap_score(answer, context) >= threshold
