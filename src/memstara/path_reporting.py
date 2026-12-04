# To trace how this module is used, follow its import in report_inputs.py and specialist_xai.py.
# For concrete inputs and expected outcomes, see ../../tests/test_path_reporting.py and
# ../../tests/test_feature_audit.py.
"""Source-relative path disclosure; advisory only, never a selection policy.

Evidence is agent-declared use checked against archived annotations, not proof of
internal reasoning or clinical validity. Historical handoffs remain unchanged.
"""
from __future__ import annotations

import hashlib
import json

VERSION = "path_provenance_v1"
KEY = "path_reporting_policy"


def obj(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def enabled(plan):
    return obj(plan).get(KEY) == VERSION


def freeze(state, previous):
    from memstara.knowledge_sources.exploration_sources import provider_for
    if previous is None and getattr(provider_for(state), "reports_graph_paths", False):
        state[KEY] = VERSION
    elif previous and KEY in previous:
        state[KEY] = previous[KEY]
    else:
        state.pop(KEY, None)


def no_knowledge(plan, trial):
    from memstara.pipeline.no_knowledge import selected
    return obj(plan.get("knowledge_policy")).get("mode") == "no_okf" or selected(plan, trial)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def task_provenance(refs, config_path, *, run_tag, trial, question_id, path_uses=None,
                    snapshot=None, mappings=None, columns=None):
    from memstara.knowledge_sources.exploration_sources import provider_for
    reporting = getattr(provider_for(snapshot), "path_reports", None)
    if reporting is None:
        return {"run_tag": run_tag, "trial": trial, "question_id": question_id,
                "source_ids": list(dict.fromkeys(refs)), "attribution": "agent_declared_sources"}
    return reporting.task_provenance(refs, config_path, run_tag=run_tag, trial=trial, question_id=question_id,
                                     path_uses=path_uses, snapshot=snapshot, mappings=mappings, columns=columns)


def handoff(plan, task):
    from memstara.knowledge_sources.exploration_sources import provider_for
    if not enabled(plan):
        return None
    reader = provider_for(plan)
    if not reader.external or no_knowledge(plan, task["trial"]):
        if task.get("run_tag") != plan.get("run_tag"):
            raise ValueError("Path provenance task belongs to another execution")
        from memstara.knowledge_sources.model_only import empty_handoff
        return empty_handoff(task)
    reporting = getattr(reader, "path_reports", None)
    if reporting is None:
        return None
    value = reporting.handoff(plan, task)
    if value is not None and plan.get("knowledge_mode"):
        value["knowledge_mode"] = plan["knowledge_mode"]
    return value


def audit(record, text):
    from memstara.knowledge_sources.exploration_sources import provider_for
    evidence = obj(obj(record).get("evidence"))
    if evidence.get("status") == "not_applicable":
        return {"version": VERSION, "evidence_sha256": evidence.get("evidence_sha256"),
                "disclosure_required": False, "status": "not_applicable", "findings": [],
                "semantic_correctness": "not_assessed", "blocking": False}
    reporting = provider_for({"knowledge_mode": record["knowledge_mode"]} if record and "knowledge_mode" in record else {}).path_reports
    return reporting.audit(record, text)
