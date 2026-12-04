# To trace how this module is used, follow its import in core.py and board.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_selection_search.py and
# ../../../tests/test_okf_concept_origin.py.
"""Question generation without dataset access; mapping belongs to the answering stage."""

import json

from memstara.pipeline.stage_contracts import (
    CONTRACTS, QUESTION_INPUT_POLICY as VERSION, no_external_knowledge as no_external_knowledge,
)
TOOLS = CONTRACTS["question"].tools


def enabled(plan):
    return (plan or {}).get("question_input_policy") == VERSION


def allowed_tools(plan):
    """Runtime isolation, including callers without a frozen policy yet."""
    from memstara.knowledge_sources.exploration_sources import provider_for
    return frozenset(provider_for(plan).question_tools(plan))


def tools_for(tools, plan):
    allowed = allowed_tools(plan)
    return [tool for tool in tools if (tool.get("tool_name") or tool.get("name")) in allowed]


def instructions(plan):
    return json.dumps({"target": plan["y_column"]})
