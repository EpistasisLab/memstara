# To trace how this module is used, follow its import in call_policy.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_scientific_policy.py and
# ../../../tests/test_agent_explorer.py.
"""Raw feedback tools remain unavailable; iterative evidence is frozen and supplied by the driver."""

from memstara.pipeline.stage_contracts import CONTRACTS, LEGACY_QUESTION_TOOLS, optional_tools
PRIMARY_QUESTION_TOOLS = LEGACY_QUESTION_TOOLS
PRIMARY_MAPPING_TOOLS = CONTRACTS["hypothesis"].tools


# For a worked input to check_primary_tools(), see test_reporting_keeps_result_access in
# ../../../tests/test_scientific_policy.py.
def check_primary_tools(stage, tools, plan=None):
    """Fail before a model call if feedback-capable tools enter a primary turn."""
    from memstara.evaluation import active_plan
    from memstara.pipeline.question_isolation import enabled as question_isolation_enabled, allowed_tools
    plan = active_plan() if plan is None else plan
    if stage.startswith("question") and question_isolation_enabled(plan):
        allowed = allowed_tools(plan)
        names = {t.get("tool_name") or t.get("name") for t in tools}
        if names - allowed:
            raise ValueError("Isolated question tool boundary violated")
        return
    allowed = (
        PRIMARY_QUESTION_TOOLS
        if stage.startswith("question")
        else PRIMARY_MAPPING_TOOLS
        if stage.startswith("hypothesis")
        else None
    )
    if allowed is None:
        return
    from memstara.knowledge_sources.exploration_sources import provider_for
    allowed = allowed | provider_for(plan).base_tools | optional_tools(plan, candidate=True)
    names = {tool.get("tool_name") or tool.get("name") for tool in tools}
    if names - allowed:
        raise ValueError(f"Primary hypothesis tool boundary violated: {sorted(str(n) for n in names - allowed)}")
