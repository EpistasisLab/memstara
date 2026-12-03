# To trace how this module is used, follow its import in board.py and snapshot.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_hybrid_hypothesis.py.
"""Opt-in, durable model-knowledge baseline followed by graph augmentation.

Only the new skill enables this protocol. No state or source policy of an existing
condition is changed. Baseline calls have a separate prompt and a metadata-only
tool allowlist; accepted baselines are immutable across retries.
"""

import copy
from contextvars import ContextVar
import hashlib
import json
import os
from pathlib import Path

SKILL = "hiv-model-knowledge-with-graph-augmentation"
VERSION = "model_knowledge_graph_augmentation_v1"
BASE_CALL = ContextVar("memstara_hybrid_baseline_call", default=False)
BASE_TOOLS = frozenset({"lookup_predictor_catalog", "freeze_hybrid_candidate"})


def selected(plan, wave):
    if not plan:
        return False
    if plan.get("combination_plan"):
        from memstara.combinations import loop_flavors

        names = [
            a["id"] for a in loop_flavors(plan["combination_plan"], wave + 1)["agents"] if a["stage"] == "hypothesis"
        ]
    else:
        names = plan.get("books", {}).get("hypothesis", [])
    if SKILL in names and names != [SKILL]:
        raise ValueError("The hybrid skill requires its own scheduled condition")
    return names == [SKILL]


def require(plan, wave):
    if not selected(plan, wave) or plan.get("hybrid_policy", {}).get("version") != VERSION:
        raise ValueError("This execution has no frozen hybrid protocol; start a new hybrid condition")


def freeze_policy(state, previous=None):
    if SKILL not in state.get("books", {}).get("hypothesis", []):
        return
    if previous is None:
        raise ValueError("The retired hybrid hypothesis skill requires a saved run prompt")
    policy = previous.get("hybrid_policy", {})
    if policy.get("version") != VERSION or not policy.get("baseline_prompt"):
        raise ValueError("Historical hybrid execution has no verified protocol")
    state["hybrid_policy"] = copy.deepcopy(policy)


def baseline_scope(plan):
    profile = (plan or {}).get("research_profile") or {}
    config = profile.get("configuration", {})
    return {
        **plan,
        "no_knowledge_condition": True,
        "knowledge_policy": {"mode": "no_okf", "retrieval_enabled": False},
        "knowledge_mode": "llm_only",
        "knowledge_hashes": {},
        "knowledge_path": "",
        "research_profile": {"configuration": {**config, "knowledge_mode": "llm_only", "knowledge_path": ""}}
        if profile
        else None,
    }


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def state_path(plan, wave):
    require(plan, wave)
    config = os.environ.get("MEMSTARA_RUN_CONFIG")
    if not config:
        raise ValueError("Hybrid requires the frozen execution configuration")
    root = Path(config).resolve().parent
    return root / f"hybrid_baseline_{wave}.json"


def read_baseline(plan, wave, *, required=True):
    path = state_path(plan, wave)
    if not path.exists() and not required:
        return None
    if path.is_symlink():
        raise ValueError("Hybrid baseline cannot be a symlink")
    record = json.loads(path.read_text())
    expected = {"run_tag": plan["run_tag"], "config_hash": plan["config_hash"], "wave": wave, "version": VERSION}
    if any(record.get(k) != v for k, v in expected.items()):
        raise ValueError("Hybrid baseline belongs to another execution")
    if record.get("sha256") != digest({k: v for k, v in record.items() if k != "sha256"}):
        raise ValueError("Hybrid baseline checksum changed")
    return record


# For a worked input to save_baseline(), see
# test_hybrid_can_keep_baseline_when_no_supported_addition_exists in
# ../../../tests/test_hybrid_hypothesis.py.
def save_baseline(plan, wave, proposal):
    require(plan, wave)
    if type(wave) is not int or wave < 0:
        raise ValueError("Hybrid wave must be a nonnegative integer")
    from memstara.pipeline.question_contract import make_contract
    from memstara.pipeline.feature_selection import validate

    contract = make_contract({**proposal, "origin_wave": wave}, baseline_scope(plan))
    columns = [r["column"] for r in contract["proposed_mapping"]]
    validate(columns, plan, wave)
    record = {
        "version": VERSION,
        "run_tag": plan["run_tag"],
        "config_hash": plan["config_hash"],
        "wave": wave,
        "contract": contract,
        "columns": columns,
        "provenance": "isolated_model_knowledge",
    }
    record["sha256"] = digest(record)
    path = state_path(plan, wave)
    if path.exists():
        if read_baseline(plan, wave) != record:
            raise ValueError("Accepted hybrid baseline is immutable; reuse it unchanged")
        return record
    # The execution owner serializes writers; exclusive creation also prevents a
    # concurrent tool call from replacing an already accepted candidate.
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        json.dump(record, stream, ensure_ascii=False, allow_nan=False)
        stream.flush()
        os.fsync(stream.fileno())
    return record


def contract_metadata(plan, wave, mapping):
    record = read_baseline(plan, wave)
    original = record["contract"]["proposed_mapping"]
    if not isinstance(mapping, list) or mapping[: len(original)] != original:
        raise ValueError("Keep every frozen baseline mapping first, exactly unchanged")
    additions = mapping[len(original) :]
    if any(r.get("column") in record["columns"] or not r.get("source_id") for r in additions):
        raise ValueError("Only additional, source-grounded columns may augment the baseline")
    return {
        "version": VERSION,
        "baseline_sha256": record["sha256"],
        "baseline_columns": record["columns"],
        "baseline_mapping": original,
        "augmentation_columns": [r["column"] for r in additions],
    }


# For a worked input to prepare_baseline(), see
# test_prepare_baseline_reuses_receipt_without_another_agent_call in
# ../../../tests/test_hybrid_hypothesis.py.
async def prepare_baseline(plan, wave, registry, tools, invoke):
    require(plan, wave)
    stored = read_baseline(plan, wave, required=False)
    if stored:
        return stored
    from memstara.pipeline.core import _ensure_agent, ModelConfig
    from memstara.stage_models import deployment_profiles, for_stage

    profiles = plan.get("stage_models") or deployment_profiles()
    identity = digest([plan["run_tag"], wave])[:24]
    agent = await _ensure_agent(
        "memstara-hybrid-baseline-" + identity,
        **plan["hybrid_policy"]["baseline_prompt"],
        model_config=ModelConfig(**for_stage(profiles, "question")),
        pattern_config={"execution_pattern": "reason_act"},
    )
    allowed = [t for t in tools if (t.get("tool_name") or t.get("name")) in BASE_TOOLS]
    if {t.get("tool_name") or t.get("name") for t in allowed} != BASE_TOOLS:
        raise ValueError("Hybrid metadata catalog / freeze tools are unavailable")
    prompt = json.dumps({"origin_run": plan["run_tag"], "origin_wave": wave,
                         "target": plan.get("y_column"), "knowledge_condition": "no_okf", "limit": 1})
    for attempt in range(2):
        token = BASE_CALL.set(True)
        try:
            await invoke(
                agent.id, prompt, tools=allowed, registry=registry, stage=f"question-baseline{wave}-{attempt + 1}"
            )
        finally:
            BASE_CALL.reset(token)
        stored = read_baseline(plan, wave, required=False)
        if stored:
            return stored
        prompt = json.dumps({**json.loads(prompt), "baseline_receipt": "missing"})
    raise ValueError("Hybrid baseline was not frozen; no graph or downstream call was started")
