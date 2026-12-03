# To trace how this module is used, follow its import in board.py and call_policy.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_board_ablation.py.
"""Explicit no-OKF experimental condition; does not erase pretrained model knowledge."""

def enabled(plan):
    return (plan or {}).get("knowledge_policy", {}).get("mode") == "no_okf"


def filter_tools(tools, plan):
    if not enabled(plan):
        return tools
    return [t for t in tools if t.get("server") != "okf" and not str(t.get("tool_name", "")).startswith("okf_")]
