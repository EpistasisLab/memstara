"""Read model-facing message and tool templates from packaged Markdown."""

from collections.abc import Callable
from functools import cache
import re

from memstara.paths import AGENT_GUIDANCE_DIR

CONDITIONAL_MARKER = "\n\n<!-- conditional-instructions -->\n"
SECTION = re.compile(r"^### ([\w-]+)\n\n````text\n(.*?)\n````$", re.MULTILINE | re.DOTALL)


@cache
def guidance_document(document: str) -> Callable[[str], str]:
    """Bind a module's section lookups to one document and preserve exact wording."""
    path = AGENT_GUIDANCE_DIR / (document + ".md")
    sections = {}
    _, marker, conditional = path.read_text(encoding="utf-8").partition(CONDITIONAL_MARKER)
    if not marker:
        raise ValueError(f"Missing conditional instructions in {document}")
    for name, body in SECTION.findall(conditional):
        if name in sections:
            raise ValueError(f"Duplicate guidance section {document}#{name}")
        sections[name] = body

    def lookup(section: str) -> str:
        try:
            return sections[section]
        except KeyError as exc:
            raise KeyError(f"Missing guidance section {document}#{section}") from exc

    return lookup
