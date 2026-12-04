"""Archived review records remain readable under both historical directory layouts."""
import json

import pytest

from memstara.pipeline import archived_concept_assessment as review


@pytest.mark.parametrize("relative_path", [
    "concept_evidence_review/review-7.json",
    "question_semantic_review/question-7.json",
])
def test_saved_review_is_scoped_to_run_and_task(tmp_path, relative_path):
    path = tmp_path / relative_path
    path.parent.mkdir()
    record = {"run_tag": "run", "question_id": 7, "concepts": ["X"], "evidence": ["excerpt"]}
    path.write_text(json.dumps(record))
    config = tmp_path / "config.json"
    assert review.saved_review(config, 7, "run") == record
    assert review.task_review(config, 7, "run") == {k: v for k, v in record.items() if k != "evidence"}
    assert review.task_review(config, 7, "other") is None
    assert review.task_review(config, 8, "run") is None


def test_retired_review_has_no_bundled_prompt():
    from memstara.paths import AGENT_GUIDANCE_DIR
    from memstara.pipeline.prompts import prompt_file

    for key in ("board/concept_evidence_review", "board/question_review"):
        assert not (AGENT_GUIDANCE_DIR / prompt_file(key)).exists()
