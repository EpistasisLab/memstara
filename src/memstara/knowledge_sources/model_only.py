"""Discovery without an external source. No reading tools or citations are available."""

discovery_instruction = "board/exploration_instruction_no_knowledge"
external = False
server = None
base_tools = report_tools = read_tools = frozenset()
bundle_env = None


def discovery_session(*args, read_source=None, registry=None):
    from memstara.pipeline.exploration_session import ModelKnowledgeSession
    return ModelKnowledgeSession(*args)


def freeze_reading_policy(state):
    state["hypothesis_policy"]["llm_only_exploration"] = True


def question_tools(plan):
    return {"propose_questions"}


def evidence_mode(plan):
    return {"evidence_mode": "no_okf"}


def source_ids(item, plan):
    if (item.get("source_ids") not in (None, []) or item.get("source_tags") not in (None, [])
            or item.get("path_uses") or item.get("okf_concept_ids")):
        raise ValueError("Model-only discovery cannot claim external sources")
    return []


def origin_fields(item, concepts, plan):
    return {}


def validate_label(concept):
    pass


def registration_context(plan, resume_state):
    return plan


def registration(item, contract, plan):
    if set(item) != {"predictor_concepts", "rationale", "origin_wave"}:
        raise ValueError("Submit only predictor_concepts and a general-knowledge rationale")
    return [], [{} for _ in contract["predictor_concepts"]], ""


def cited_source_ids(origin):
    return ()


def frozen_origin_policy(previous):
    return None


def proposal_evidence(args):
    return []


def bundle_hashes():
    return {}


def assess_citations(mapping, sources, path_uses, flag):
    declared = list(path_uses or []) + [m for m in mapping or [] if isinstance(m, dict) and m.get("evidence_path_id")]
    for item in declared:
        if isinstance(item, dict):
            flag("no_knowledge_path", None, "Graph paths are present in a No Knowledge mapping.", "confirmed_issue")



reports_graph_paths = True  # Record that path evidence is inapplicable for this control.


def feature_evidence(origin, match):
    return ()


def audit_mapping(root, tag, contract, concept, no_knowledge, evaluation, trial, column):
    claimed = any(isinstance(o, dict) and o.get("concept") == concept for o in contract.get("concept_origins", []))
    status = ("Review required - No Knowledge includes a source claim" if claimed
              else "Not applicable - No Knowledge (no external source claim)")
    return status, {}, [], ["No Knowledge"], "not_applicable", "Not applicable", [], "No external source", False, "No Knowledge"


def empty_handoff(task):
    from memstara.path_reporting import VERSION, digest, obj
    evidence = {"version": VERSION, "status": "not_applicable", "attribution": "agent_declared_use_source_validated",
                "scientific_validity": "not_assessed", "paths": [], "features": [], "diagnostics": [],
                "disclosure_required": False}
    evidence["evidence_sha256"] = digest(evidence)
    branch = obj(obj(task.get("evaluation")).get("interpretation_branch"))
    return {"version": VERSION, "run_tag": task["run_tag"], "trial": task["trial"],
            "source_task_id": branch.get("source_task_id", task["task_id"]),
            "question_id": task.get("question_id"), "evidence": evidence}
