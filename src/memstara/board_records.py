# To trace how this module is used, follow its import in pipeline/final_board.py and
# mcp_servers/blackboard.py.
"""Full task projection shared by the blackboard tool and the run archive."""

import json


BOARD_DETAIL_COLUMNS = """task_id, run_tag, trial, perspective, status, task_type,
    hypothesis, columns, okf_concept_ids, match_trace, question_id, subset_path,
    y_column, columns_used, columns_missing, claimed_by, auc, feature_importance,
    model, interpretation, attempts, error, evaluation"""


def decode_board_row(record):
    row = dict(record)
    for key in ("columns", "okf_concept_ids", "match_trace", "columns_used", "columns_missing",
                "feature_importance", "evaluation"):
        if key in row:
            value = row[key]
            row[key] = json.loads(value) if isinstance(value, str) else value or ({} if key == "feature_importance" else [])
    return row
