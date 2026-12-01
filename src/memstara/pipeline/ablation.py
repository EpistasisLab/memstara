"""Explicit no-OKF experimental condition; does not erase pretrained model knowledge."""

from memstara.guidance_text import guidance_document

_guidance_text = guidance_document("hypothesis_agent/instructions/blind_exploration_no_knowledge")

INSTRUCTIONS = _guidance_text("experiment_condition_okf_retrieval_is_disabled")


def enabled(plan):
    return (plan or {}).get("knowledge_policy", {}).get("mode") == "no_okf"


def filter_tools(tools, plan):
    if not enabled(plan):
        return tools
    return [t for t in tools if t.get("server") != "okf" and not str(t.get("tool_name", "")).startswith("okf_")]
