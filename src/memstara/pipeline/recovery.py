"""Bounded recovery driven by persisted artifacts, never by agent prose."""
import asyncio
import re

MAX_ATTEMPTS = 2


async def ensure_artifact(invoke, present, *, attempts=MAX_ATTEMPTS):
    """Check before replay, including when a call failed after committing its work.

    A failed presence read propagates: uncertainty is not permission to replay a
    mutation. Cancellation also propagates immediately. Callers must additionally
    provide idempotent writes for the commit/check race.
    """
    if attempts < 1:
        raise ValueError("attempts must be positive")
    last_error = None
    for attempt in range(attempts):
        if await present():
            return True, None
        try:
            await invoke(attempt)
        except Exception as exc:
            last_error = type(exc).__name__
        if await present():
            return True, None
        if attempt + 1 < attempts:
            await asyncio.sleep(0)  # cancellation checkpoint; no held DB connection
    return False, last_error or "No persisted artifact after bounded attempts"


def complete_interpretation(text):
    """Accept a substantive structured agent response, not a completion claim."""
    if not isinstance(text, str) or len(text.strip()) < 200:
        return False
    lowered = text.casefold().replace("**", "")
    legacy = all(label in lowered for label in (
        "assessment:", "biological/clinical meaning:", "how the model uses the features:",
        "actionability and threshold:", "limitations and next validation:"))
    if legacy:
        return True
    # The current technical skill intentionally excludes the former clinical
    # sections. Require content under every mandatory section, not just headings.
    sections = re.split(r"(?m)^##\s+([^\n]+)\n", lowered)
    bodies = {re.sub(r"^\d+[.)]\s*", "", sections[i].strip()): sections[i + 1].strip()
              for i in range(1, len(sections) - 1, 2)}
    attribution = bodies.get("feature attribution (shap)")
    if not attribution:
        # Numbered skill headings and a parent attribution section containing a
        # substantive SHAP subsection are equivalent to the flat template.
        candidate = bodies.get("feature attribution", "")
        content = re.sub(r"(?m)^#{1,6}\s+[^\n]*", "", candidate).strip()
        if content and re.search(r"\bshap\b", candidate):
            attribution = content
    return bool(attribution) and all(bodies.get(title) for title in (
        "dataset summary", "model summary", "model-native feature importance",
        "technical observations"))
