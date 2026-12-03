# To trace how this module is used, follow its import in pipeline/board.py and control/request.py.
# For concrete inputs and expected outcomes, see ../../tests/test_explanation_length.py.
"""Per-execution Explanation narrative length; never edits contributed skills."""

import math
import re

DEFAULT_WORDS = 250
MAX_WORDS = 10000


def assessment(text, words):
    """Count narrative words, excluding fenced records and link destinations."""
    if words is None:
        return None
    words = validate(words)
    narrative = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
    narrative = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", narrative)
    count = len(re.findall(r"\b\w+(?:['’\-]\w+)*\b", narrative))
    lower, upper = max(1, math.floor(words * 0.8)), math.ceil(words * 1.2)
    return {
        "target_words": words,
        "actual_words": count,
        "minimum_words": lower,
        "maximum_words": upper,
        "within_range": lower <= count <= upper,
    }


async def refine(text, entry, words, invoke):
    """Bounded read-only revisions; every call remains visible to the normal recorder."""
    audit = assessment(text, words)
    if audit is None:
        return text, entry
    attempts = [dict(audit, run_id=entry.get("run_id"))]
    for _ in range(2):
        if audit["within_range"]:
            break
        revised, revised_entry = await invoke(text, audit)
        if revised_entry.get("status") != "completed" or not revised.strip():
            attempts.append({"status": "revision_unavailable", "run_id": revised_entry.get("run_id")})
            break
        text, entry = revised, revised_entry
        audit = assessment(text, words)
        attempts.append(dict(audit, run_id=entry.get("run_id")))
    return text, {**entry, "explanation_length": {**audit, "attempts": attempts}}


def validate(value):
    if type(value) is not int or not 1 <= value <= MAX_WORDS:
        raise ValueError("Explanation report length must be a whole number from 1 to 10000 words")
    return value


def frozen_words(args, previous=None):
    # Old checkpoints retain their original unrestricted prompt.
    if previous is not None:
        value = previous.get("explanation_words")
        return None if value is None else validate(value)
    return validate(getattr(args, "explanation_words", DEFAULT_WORDS))
