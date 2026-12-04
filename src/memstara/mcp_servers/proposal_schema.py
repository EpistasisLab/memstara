"""Blackboard wire types. The selected reader validates each opaque concept origin."""
from typing import Any, NotRequired
from typing_extensions import TypedDict


class QuestionProposal(TypedDict):
    predictor_concepts: list[str]
    source_tags: NotRequired[list[str]]
    rationale: str
    source_ids: NotRequired[list[str]]
    target: NotRequired[str]
    text: NotRequired[str]
    parent_task_ids: NotRequired[list[int]]
    learning_goal: NotRequired[str]
    proposed_mapping: NotRequired[list["FeatureMapping"]]
    concept_origins: NotRequired[list[dict[str, Any]]]


class FeatureMapping(TypedDict):
    concept: str
    column: str
    source_id: str
    rationale: str
    mapping_kind: NotRequired[str]
    evidence_quote: NotRequired[str]
    evidence_path_id: NotRequired[str]
    retrieval_id: NotRequired[str]
    matcher_query: NotRequired[str]
