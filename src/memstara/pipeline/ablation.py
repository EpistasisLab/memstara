# To trace how this module is used, follow its import in board.py and call_policy.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_board_ablation.py.
"""Explicit no-OKF experimental condition; does not erase pretrained model knowledge."""

def enabled(plan):
    return (plan or {}).get("knowledge_policy", {}).get("mode") == "no_okf"


def filter_tools(tools, plan):
    if not enabled(plan):
        return tools
    from memstara.knowledge_sources.exploration_sources import is_source_tool
    return [t for t in tools if not is_source_tool(t.get("tool_name") or "", t.get("server"))]
