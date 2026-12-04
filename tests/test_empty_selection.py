# This test imports local code from ../src/memstara/pipeline/empty_selection.py and
# ../src/memstara/pipeline/final_feature_selection.py.
# Cases include "empty selection links every match but keeps evidence out of selection input" and
# "literal agreement does not assign scientific fit".
import asyncio
import json
from unittest.mock import AsyncMock

from memstara.pipeline.final_feature_selection import select_final_features


def test_empty_selection_links_every_match_but_keeps_evidence_out_of_selection_input():
    conn = AsyncMock()
    def row(i, name, column):
        return {"concept_id": i, "concept_name": name, "rationale": "original rationale", "concept_evidence": '{"source_id":"paper"}',
                "feature_name": column, "cosine_similarity": .86 if column else None}
    conn.fetch.side_effect = [[{"feature_name": "BMI"}, {"feature_name": "urinary symptoms"}], [
        row(1, "nutritional status", "BMI"), row(2, "housing", "urinary symptoms"),
        row(3, "body mass index", "BMI"), row(4, "social support", None)]]
    plan = {"feature_context": {"features": [{"column": "BMI"}, {"column": "urinary symptoms"}]},
            "hypothesis_policy": {"final_feature_selection": {"prompt": "frozen"}}, "y_column": "target"}
    async def ask(plan, messages, *, tools):
        assert messages[0]["content"] == "frozen"
        assert set(json.loads(messages[1]["content"])) == {"objective", "target", "hypothesis_skill", "candidates"}
        args = {"columns": [], "exclusion_reason": "no direct social exposure",
                "excluded_candidate_groups": [{"category": "complementary_measurement", "columns": ["BMI"], "reason": "nutritional context"}]}
        return {"tool_calls": [{"function": {"name": "submit_final_features", "arguments": json.dumps(args)}}]}
    asyncio.run(select_final_features(conn, 7, plan, "", ask, {}))
    decision = json.loads(conn.execute.await_args.args[2])
    assert decision["columns"] == []
    audit = decision["empty_selection_audit"]
    assert audit["candidate_exclusion_reasons"]["BMI"][0]["category"] == "complementary_measurement"
    assert audit["without_individual_reason"] == ["urinary symptoms"]
    assert [len(c["matches"]) for c in audit["concepts"]] == [1, 1, 1, 0]
    assert audit["concepts"][0]["origin"]["source_id"] == "paper"



def test_literal_agreement_does_not_assign_scientific_fit():
    from memstara.pipeline.empty_selection import label_comparison

    assert label_comparison("body mass index (nutritional status)", "BMI") == "matches_initials"
    assert label_comparison("housing instability", "DX__R39.9__Lower urinary tract symptoms") == "no_literal_agreement"


def test_schema_rejection_retries_same_request_once_before_writing_selection():
    import pytest

    plan = {"feature_context": {"features": [{"column": "rpm"}]},
            "hypothesis_policy": {"final_feature_selection": {"prompt": "frozen"}}, "y_column": "fault"}
    rejected = {"invalid_arguments": True, "usage_record": {"attempt": 1}}
    valid = {"tool_calls": [{"function": {"name": "submit_final_features", "arguments": '{"columns":["rpm"]}'}}]}
    for second in [valid, rejected]:
        conn = AsyncMock()
        conn.fetch.return_value = [{"feature_name": "rpm"}]
        ask = AsyncMock(side_effect=[rejected, second])
        selection = select_final_features(conn, 7, plan, "", ask, {})
        if second is valid:
            asyncio.run(selection)
            conn.execute.assert_awaited_once()
            assert json.loads(conn.execute.await_args.args[-1])["rejected_attempt_usage"] == {"attempt": 1}
        else:
            with pytest.raises(ValueError, match="requires one submit"):
                asyncio.run(selection)
            conn.execute.assert_not_awaited()
        assert ask.await_args_list == [ask.await_args_list[0]] * 2
