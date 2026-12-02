"""Explicit no-OKF experimental condition; does not erase pretrained model knowledge."""

def enabled(plan):
    return (plan or {}).get("knowledge_policy", {}).get("mode") == "no_okf"


def filter_tools(tools, plan):
    if not enabled(plan):
        return tools
    return [t for t in tools if t.get("server") != "okf" and not str(t.get("tool_name", "")).startswith("okf_")]
