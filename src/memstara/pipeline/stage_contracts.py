# To trace how this module is used, follow its import in core.py and board.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_stage_contracts.py and
# ../../../tests/test_v1_configuration.py.
"""Single stage inventory for the board driver, tool policies and developer docs.

The inventory describes roles; domain validators remain in their own modules.
Historical names/worker IDs are compatibility identifiers, never migration targets.
"""
from dataclasses import dataclass
import re

from memstara.pipeline.archived_concept_assessment import is_archived_assessment_stage

VERSION = "board_stage_contracts_v1"
QUESTION_INPUT_POLICY = "isolated_question_inputs_v1"


@dataclass(frozen=True)
class StageContract:
    key: str
    title: str
    prompt: str | None
    skill_role: str | None
    inputs: tuple[str, ...]
    output: str
    tools: frozenset[str]
    servers: frozenset[str]
    validator: str
    next_stage: str | None
    records: tuple[str, ...]


STAGES = (
    StageContract("question", "Question generation (archived dataset stage)", None, "hypothesis",
                  ("fixed target", "selected hypothesis skill", "permitted knowledge"),
                  "Saved conceptual question; no CSV mappings",
                  frozenset({"okf_list_domains", "okf_search", "okf_read", "propose_questions"}),
                  frozenset({"okf", "memstara-blackboard"}), "question_contract.make_contract",
                  "hypothesis", ("question_contract", "generation_audit", "step_evidence")),
    StageContract("concept_evidence_review", "Concept evidence review (archived stage)", "board/concept_evidence_review", None,
                  ("saved concepts", "verified pre-submission OKF excerpts"),
                  "Advisory concept support assessments; no question mutation",
                  frozenset(), frozenset(), "concept_evidence_review.saved_review",
                  "hypothesis", ("concept_evidence_review", "step_evidence")),
    StageContract("hypothesis", "Hypothesis / feature mapping", "board/hypothesis", "hypothesis",
                  ("assigned question", "permitted OKF", "eligible CSV catalog", "selection rules"),
                  "Saved task with original CSV predictors and mapping rationales",
                  frozenset({"okf_list_domains", "okf_search", "okf_read",
                             "match_concepts", "match_concept", "claim_question", "create_task"}),
                  frozenset({"okf", "memstara-data", "memstara-blackboard", "semantic-matcher"}),
                  "question_contract.validate_mapping; feature_selection.validate; evidence_review.final_review",
                  "data", ("feature_mapping", "evidence_review", "generation_audit")),
    StageContract("data", "Data preparation", "board/data", "data",
                  ("saved task", "CSV", "frozen split and preprocessing contract"),
                  "Prepared data and recorded split/preprocessing decisions",
                  frozenset({"describe_dataset", "slice_columns", "claim_task", "submit_result"}),
                  frozenset({"memstara-data", "memstara-blackboard"}), "data_allocation; mcp_servers.data",
                  "ml", ("task evaluation", "data artifacts", "step_evidence")),
    StageContract("ml", "Model training and evaluation", "board/ml", "ml",
                  ("prepared task", "frozen model configuration", "evaluation split"),
                  "Saved model, scores and evaluation artifacts",
                  frozenset({"get_ml_configuration", "train_and_score", "claim_task", "submit_result"}),
                  frozenset({"memstara-ml", "memstara-blackboard"}), "ml_configuration; evaluation",
                  "interpreter", ("results", "model artifacts", "step_evidence")),
    StageContract("interpreter", "Interpretation", "board/interpreter", "interpreter",
                  ("saved model/results", "selected interpretation skill"),
                  "Saved interpretation and attribution artifacts",
                  frozenset({"claim_task", "submit_result"}), frozenset({"memstara-blackboard"}),
                  "interpretation_fanout; pipeline.recovery", "report", ("interpretation artifacts", "step_evidence")),
    StageContract("report", "Explanation", "board/report", "report",
                  ("saved analysis and interpretation", "permitted knowledge", "selected explanation skill"),
                  "Saved explanation; length/citation findings retained",
                  frozenset({"read_results", "okf_search", "okf_read", "get_feature_evidence"}),
                  frozenset({"okf", "memstara-blackboard"}), "specialist_explanation; explanation_length",
                  None, ("explanation_io", "report_status", "step_evidence")),
)
CONTRACTS = {stage.key: stage for stage in STAGES}
# Five durable scheduled workers; question and review have isolated per-run identities.
WORKER_KEYS = ("hypothesis", "data", "ml", "interpreter", "report")
LEGACY_QUESTION_TOOLS = CONTRACTS["question"].tools | {"read_question_catalog"}


def stage_key(stage):
    if is_archived_assessment_stage(stage) or stage in ("concept_evidence_review", "question_review"):
        return "concept_evidence_review"
    match = re.fullmatch(r"(question|hypothesis|data|ml|interpret(?:er)?|report)(?:[#0-9-].*)?", stage)
    if not match:
        raise ValueError(f"Unknown pipeline stage: {stage}")
    return "interpreter" if match[1] == "interpret" else match[1]


def no_external_knowledge(plan):
    return bool((plan or {}).get("no_knowledge_condition")) or (plan or {}).get("knowledge_policy", {}).get("mode") == "no_okf"


def new_hypothesis_mode(knowledge_mode, data_mode):
    return "matcher_no_feedback" if data_mode == "dataset" and knowledge_mode in ("okf", "llm_only") else "legacy"


def require_dataset_exploration(policy):
    """Reject frozen runs which would dispatch the retired question writer."""
    if policy.get("mode") != "matcher_no_feedback" or policy.get("no_knowledge_matching") != "concept_feature_matching_v1":
        raise ValueError("The legacy dataset question writer is retired. Start a new dataset experiment.")


def hypothesis_mode(plan, wave):
    mode = (plan or {}).get("hypothesis_policy", {}).get("mode", "legacy")
    if mode == "legacy":
        return "legacy"
    from memstara.pipeline.no_knowledge import selected

    if selected(plan, wave):
        return mode if plan["hypothesis_policy"].get("no_knowledge_matching") == "concept_feature_matching_v1" else "legacy"
    return "legacy" if no_external_knowledge(plan) else mode


def question_tool_names(plan):
    if (plan or {}).get("question_input_policy") != QUESTION_INPUT_POLICY:
        return set(LEGACY_QUESTION_TOOLS)
    from memstara.pipeline.question_isolation import allowed_tools
    return set(allowed_tools(plan))


def optional_tools(plan, *, candidate=False):
    """Shared optional capabilities; stage-specific restrictions are applied last."""
    from memstara.pipeline.context_payloads import enabled as context_enabled
    from memstara.pipeline.evidence_review import enabled as review_enabled

    names = {"read_context_payload"} if context_enabled(plan) else set()
    if candidate and review_enabled(plan):
        names.add("review_candidate")
    if candidate and (plan or {}).get("question_feasibility_policy") == "explicit_columns_v1":
        names.add("lookup_predictor_catalog")
    return names


def required_tools(plan, *, report_only=False, no_curator=False):
    """Startup checks consume the same base definitions as tool provisioning."""
    result = {key: set(CONTRACTS[key].tools) for key in WORKER_KEYS}
    result["question"] = question_tool_names(plan)
    if (plan or {}).get("hybrid_policy"):
        from memstara.pipeline.hybrid import BASE_TOOLS
        result["hybrid_base"] = set(BASE_TOOLS)
    if report_only:
        result = {"report": result["report"]}
    elif no_curator:
        result.pop("question")
    if (plan or {}).get("knowledge_policy", {}).get("mode") == "no_okf":
        result = {key: {n for n in names if not n.startswith("okf_")} for key, names in result.items()}
    return result


def describe():
    """Human-readable static inventory, not a substitute for a frozen call receipt."""
    from dataclasses import asdict
    return {
        "version": VERSION,
        "notice": "Base stage inventory. Historical and condition-specific policies resolve at runtime; inspect call receipts for actual tools and prompts.",
        "stages": [{**asdict(stage), "tools": sorted(stage.tools), "servers": sorted(stage.servers)} for stage in STAGES],
    }


if __name__ == "__main__":
    import json
    print(json.dumps(describe(), indent=2))
