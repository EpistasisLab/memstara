# This test imports local code from ../src/memstara/research_visibility.py.
# Cases include "combined and original allowed other sources blocked" and "deployed policy uses only
# the combined HIV corpus".
"""Allow both saved HIV corpora without broadening access to other sources."""
import json

import pytest

from memstara.research_visibility import require_source_access, selection_policy


def test_combined_and_original_allowed_other_sources_blocked(tmp_path):
    dataset = str(tmp_path / "hiv.csv")
    old = str(tmp_path / "hiv")
    combined = str(tmp_path / "hiv-combined")
    (tmp_path / "app-selection.json").write_text(json.dumps({
        "allowed_sources": {"dataset_path": dataset, "knowledge_path": [old, combined]}
    }))
    for knowledge in (old, combined):
        require_source_access({"dataset_path": dataset, "knowledge_path": knowledge}, tmp_path)
    with pytest.raises(ValueError, match="not permitted"):
        require_source_access({"dataset_path": dataset, "knowledge_path": str(tmp_path / "heart-failure")}, tmp_path)
    require_source_access({"dataset_path": dataset, "knowledge_path": "", "knowledge_mode": "llm_only"}, tmp_path)
    with pytest.raises(ValueError, match="must not select"):
        require_source_access({"dataset_path": dataset, "knowledge_path": combined, "knowledge_mode": "llm_only"}, tmp_path)
    with pytest.raises(ValueError, match="not permitted"):
        require_source_access({"dataset_path": str(tmp_path / "other.csv"), "knowledge_path": combined}, tmp_path)


@pytest.mark.parametrize("paths", [[], ["relative"], [None], {"path": "/hiv"}])
def test_invalid_knowledge_allowlist_rejected(tmp_path, paths):
    (tmp_path / "app-selection.json").write_text(json.dumps({
        "allowed_sources": {"dataset_path": "/hiv.csv", "knowledge_path": paths}
    }))
    with pytest.raises(ValueError):
        selection_policy(tmp_path)


def test_deployed_policy_uses_only_the_combined_hiv_corpus(tmp_path):
    from pathlib import Path
    from memstara.research_visibility import require_new_knowledge, visible_records

    template = Path(__file__).resolve().parents[1] / "deployment/hiv-combined-selection.json"
    (tmp_path / "app-selection.json").write_bytes(template.read_bytes())
    policy = selection_policy(tmp_path)
    combined = policy["new_experiment_knowledge_path"]
    assert Path(combined).name == "hiv-combined"
    config = {"dataset_path": policy["allowed_sources"]["dataset_path"], "knowledge_path": combined}
    legacy = {**config, "knowledge_path": "/app/resources/knowledge/hiv"}
    require_source_access(config, tmp_path)
    with pytest.raises(ValueError, match="not permitted"):
        require_source_access(legacy, tmp_path)
    require_new_knowledge(config, policy)
    require_new_knowledge({"knowledge_mode": "llm_only"}, policy)
    with pytest.raises(ValueError, match="hiv-combined"):
        require_new_knowledge(legacy, policy)
    records = [{"id": "old", "configuration": legacy}, {"id": "new", "configuration": config}]
    assert visible_records(records, tmp_path) == records[1:]
