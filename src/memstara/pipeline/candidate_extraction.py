"""Register extra concepts from a reader's verified receipts, checkpointing each decision."""

import json

from memstara.pipeline.failures import provider_error_details
from memstara.pipeline.hypothesis_storage import register_proposals


async def collect_from_receipts(
    conn, run, state, plan, wave, ask, save, make_tool, wait, *, groups, multi_source, tool_name, extract_arguments
):
    if multi_source:
        # Discovery still reads each collection. In the final extraction decision a
        # candidate can cite any combination of the passages and rows actually read.
        pooled = []
        for group, rows in groups.items():
            for i, receipt in enumerate(rows, start=1):
                pooled.append(dict(receipt, collection=group, source_ref=f"{group}/{i}"))
        groups = {"all": pooled}
    source_results = state.setdefault("source_candidate_extraction", {})
    for source, receipts in groups.items():
        record = source_results.setdefault(source, {})
        if record.get("status") in ("completed", "no_readable_evidence", "invalid_submission"):
            continue
        if not receipts:
            record.update(status="no_readable_evidence", registered=[], rejected=[])
            await save(conn, run["exploration_id"], state)
            continue
        data = {
            "collection": source,
            "objective": plan.get("question"),
            "target": plan["y_column"],
            "evidence": receipts if multi_source else [dict(evidence_index=i, **row) for i, row in enumerate(receipts)],
        }
        system = state["messages"][state["source_start"]]
        item = {
            "type": "object",
            "properties": {
                "concept": {"type": "string"},
                "rationale": {"type": "string"},
                "evidence_index": {"type": "integer", "minimum": 0, "maximum": len(receipts) - 1},
            },
            "required": ["concept", "rationale", "evidence_index"],
        }
        if multi_source:
            del item["properties"]["evidence_index"]
            item["properties"]["sources"] = {
                "type": "array",
                "items": {"type": "string", "enum": [r["source_ref"] for r in receipts]},
                "minItems": 1,
            }
            item["required"] = ["concept", "rationale", "sources"]
        tool = make_tool(
            tool_name,
            {"all_candidates": {"type": "array", "items": item}, "no_candidate_reason": {"type": "string"}},
            ["all_candidates"],
        )
        while len(record.get("errors", [])) < 3:
            # A response may already exist after a restart. Validate that saved response before
            # spending another model call on this source.
            if "response" not in record:
                if wait:
                    await wait()
                payload = dict(data)
                if record.get("errors"):
                    payload["validation_error"] = record["errors"][-1]
                request = [system, {"role": "user", "content": json.dumps(payload)}]
                try:
                    record["response"] = await ask(plan, request, tools=[tool])
                except Exception as exc:
                    details = provider_error_details(exc)
                    if details.get("http_status") != 400:
                        raise
                    record.setdefault("errors", []).append({"stage": "source_submission", **details})
                    await save(conn, run["exploration_id"], state)
                    continue
                await save(conn, run["exploration_id"], state)
            try:
                proposals, reason = extract_arguments(record["response"], receipts, multi_source=multi_source)
                break
            except (ValueError, KeyError, TypeError) as exc:
                record.setdefault("errors", []).append(str(exc))
                record.setdefault("invalid_responses", []).append(record.pop("response"))
                await save(conn, run["exploration_id"], state)
        else:
            record.update(status="invalid_submission", registered=[], rejected=[])
            await save(conn, run["exploration_id"], state)
            continue
        async with conn.transaction():
            scoped = {**plan, "_source_extraction": True}
            result = await register_proposals(conn, scoped, wave, str(run["registration_writer"]), proposals)
            record.update(result, status="completed", no_candidate_reason=reason, proposed=len(proposals))
            await save(conn, run["exploration_id"], state)
    return [cid for r in source_results.values() for accepted in r["registered"] for cid in accepted["concept_ids"]]
