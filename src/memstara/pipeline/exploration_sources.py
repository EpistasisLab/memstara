"""Select a reading implementation from the frozen knowledge condition for one replicate."""

from functools import partial


def source_mode(plan):
    # Plans predating the explicit knowledge mode used the bundle reader.
    if plan.get("no_knowledge_condition"):
        return "llm_only"
    mode = plan.get("knowledge_mode", "okf")
    if mode not in ("llm_only", "okf"):
        raise ValueError(f"Unsupported discovery source: {mode!r}")
    return mode


def freeze_reading_policy(state):
    if source_mode(state) == "llm_only":
        state["hypothesis_policy"]["llm_only_exploration"] = True
    else:
        from memstara.pipeline import source_discovery

        source_discovery.freeze_reading_policy(state)


def discovery_session(conn, run, plan, wave, book, system, ask, wait, *, read_source=None, registry=None):
    # A mixed experiment can assign a model-only replicate inside a knowledge-enabled run.
    if source_mode(plan) == "llm_only":
        from memstara.pipeline.exploration_session import ModelKnowledgeSession

        return ModelKnowledgeSession(conn, run, plan, wave, book, system, ask, wait)

    from memstara.pipeline.okf_exploration import OkfSession, read_tool

    reader = read_source if read_source is not None else partial(read_tool, registry=registry)
    return OkfSession(conn, run, plan, wave, book, system, ask, wait, read=reader)
