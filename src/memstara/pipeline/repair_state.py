# To trace how this module is used, follow its import in board.py and question_repair.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_same_item_repair.py.
"""Bounded working feedback; full operational evidence stays outside prompts."""

import json


MAX_FEEDBACK_BYTES = 8192


def text(value, limit):
    # Never stringify nested histories into a new prompt.
    return value[:limit] if isinstance(value, str) else ""


# For a worked input to compact(), see test_bounded_feedback_does_not_embed_nested_history in
# ../../../tests/test_same_item_repair.py.
def compact(response):
    """A whitelist, not a recursive summary; valid JSON with a hard byte ceiling."""
    rows = response.get("rejected", []) if isinstance(response, dict) else []
    result = {"scope": "latest_feedback_only", "agent_explanations_verified": False,
              "rejected": [], "omitted_items": max(0, len(rows) - 4)}
    for row in rows[:4]:
        if not isinstance(row, dict):
            continue
        why = row.get("why")
        item = {"code": text(row.get("code"), 160), "action": text(row.get("action"), 600)}
        if isinstance(why, dict):
            question = why.get("question") or {}
            item.update(failure=text(why.get("failure"), 500),
                        question=text(question.get("text"), 700) if isinstance(question, dict) else "",
                        agent_declared_reason=text(why.get("agent_response"), 1500))
        else:
            item["validator_reason"] = text(why, 1200)
        result["rejected"].append(item)
    if isinstance(response, dict) and response.get("error"):
        result["error"] = text(response["error"], 500)
    while len(json.dumps(result, ensure_ascii=False).encode()) > MAX_FEEDBACK_BYTES:
        strings = [(r, k) for r in result["rejected"] for k, v in r.items() if isinstance(v, str) and len(v) > 80]
        if strings:
            row, key = max(strings, key=lambda pair: len(pair[0][pair[1]].encode()))
            row[key] = row[key][:len(row[key]) // 2]
        else:
            result["rejected"].pop()
            result["omitted_items"] += 1
        result["truncated"] = True
    return result
