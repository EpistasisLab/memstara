# To trace how this module is used, follow its import in report_inputs.py and
# mcp_servers/blackboard.py.
# For concrete inputs and expected outcomes, see ../../tests/test_specialist_explanation.py.
"""Read-only evidence from the selected columns of a single completed result."""

import json
import re
from pathlib import Path

from memstara.path_reporting import digest, no_knowledge, obj
from memstara.pipeline.checkpoint import atomic_json

TOOL = "get_feature_evidence"


def report_tools(tools):
    return [tool for tool in tools if isinstance(tool, dict) and tool.get("tool_name") == TOOL
            and tool.get("server") == "memstara-blackboard"]


def attach(record, row, plan, run_dir):
    """Issue a content-addressed reference only to the report receiving this result."""
    if row.get("run_tag") != plan.get("run_tag"):
        raise ValueError("Feature evidence belongs to another run")
    if no_knowledge(plan, row["trial"]):
        return
    selected = row.get("columns") or []
    used = set(row.get("columns_used") or selected)
    features = {name: [] for name in selected if name in used and name != row.get("y_column")}
    evaluation = obj(row.get("evaluation"))
    for match in evaluation.get("feature_mapping") or []:
        if not isinstance(match, dict):
            continue
        name = match.get("column")
        if name not in features:
            continue
        origin = obj(match.get("concept_origin"))
        for cited in (origin, *origin.get("additional_sources", [])):
            features[name].append({
                "concept": match.get("concept"), "concept_id": match.get("concept_id"),
                "match_similarity": match.get("similarity_score"), "rationale": match.get("rationale"),
                "source_id": cited.get("source_id") or match.get("source_id"),
                "evidence_quote": cited.get("evidence_quote") or match.get("evidence_quote"),
                "evidence_unit": cited.get("evidence_unit"),
                "packet_id": cited.get("packet_id"), "source_text_sha256": cited.get("source_text_sha256"),
                "path_citations": cited.get("path_citations") or [],
            })
    value = {key: row[key] for key in ("run_tag", "trial", "result_id", "task_id")}
    value["features"] = features
    ref = digest(value)
    directory = Path(run_dir) / "feature_evidence"
    if directory.is_symlink():
        raise ValueError("Invalid feature evidence directory")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    atomic_json(directory / (ref + ".json"), value)
    record["feature_evidence_reference"] = ref


def lookup(run_dir, run_tag, reference, feature=None):
    if not run_tag or not re.fullmatch(r"[0-9a-f]{64}", reference):
        raise ValueError("Invalid feature evidence reference")
    directory = Path(run_dir) / "feature_evidence"
    path = directory / (reference + ".json")
    if directory.is_symlink() or path.is_symlink():
        raise ValueError("Invalid feature evidence path")
    value = json.loads(path.read_text())
    if digest(value) != reference or value["run_tag"] != run_tag:
        raise ValueError("Feature evidence identity mismatch")
    if feature is not None:
        if feature not in value["features"]:
            raise ValueError("Feature is outside this result's selected predictors")
        value["features"] = {feature: value["features"][feature]}
    return value
