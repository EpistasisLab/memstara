"""Read archived concept evidence assessments and identify their frozen run layouts."""
import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ArchivedAssessmentLayout:
    name: str
    prompt: str
    file_prefix: str
    stage_prefix: str

    @property
    def policy_key(self):
        return self.name + "_policy"

    @property
    def version(self):
        return self.name + "_v1"

    def record_path(self, question_id):
        return Path(self.name) / f"{self.file_prefix}-{question_id}.json"


CURRENT = ArchivedAssessmentLayout("concept_evidence_review", "board/concept_evidence_review", "review", "concept-evidence-review")
LEGACY = ArchivedAssessmentLayout("question_semantic_review", "board/question_review", "question", "question-review")
VERSION = CURRENT.version


def frozen_layout(plan):
    for layout in (CURRENT, LEGACY):
        if plan.get(layout.policy_key) == layout.version:
            return layout
    return None


def is_archived_assessment_stage(stage):
    return stage.startswith(("concept-evidence-review-", "question-review-"))


def saved_review(config, question_id, run_tag):
    """Attach a saved advisory assessment to downstream task/results, never infer it."""
    if not config or type(question_id) is not int or question_id < 1:
        return None
    root = Path(config).resolve().parent
    for layout in (CURRENT, LEGACY):
        try:
            value = json.loads((root / layout.record_path(question_id)).read_text())
        except (OSError, ValueError):
            continue
        if isinstance(value, dict) and value.get("run_tag") == run_tag and value.get("question_id") == question_id:
            return value
    return None


def task_review(config, question_id, run_tag):
    """Keep result linkage and verdicts without repeating the reviewer's full input."""
    value = saved_review(config, question_id, run_tag)
    if value is None:
        return None
    return {k: v for k, v in value.items() if k != "evidence"}
