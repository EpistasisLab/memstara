# To trace how this module is used, follow its import in pipeline/board.py.
# For concrete inputs and expected outcomes, see ../../tests/test_report_inputs.py and
# ../../tests/test_path_reporting.py.
"""Bound report inputs to one loop; retain full evidence outside model context."""

import hashlib
import json
from pathlib import Path

from memstara.pipeline.checkpoint import atomic_json


# For a worked input to project(), see
# test_projection_preserves_complete_interpretation_and_excludes_raw_arrays in
# ../../tests/test_report_inputs.py.
def project(row):
    """Explicit narrative projection, never raw evaluation arrays or nested artifacts."""
    keys = (
        "result_id",
        "task_id",
        "trial",
        "question_id",
        "model",
        "auc",
        "y_column",
        "columns_used",
        "feature_importance",
        "hypothesis",
        "interpretation",
    )
    result = {key: row.get(key) for key in keys}
    omitted = []
    # The Interpretation skill's full output is the Explanation agent's input.
    # Bound auxiliary text only; oversized reports are rejected by execute's
    # request budget rather than silently losing the end of the interpretation.
    for key in ("hypothesis",):
        value = str(result.get(key) or "")
        if len(value) > 16000:
            omitted.append({"field": key, "original_characters": len(value), "included_characters": 16000})
        result[key] = value[:16000]
    evaluation = row.get("evaluation") or {}
    if isinstance(evaluation, str):
        evaluation = json.loads(evaluation)
    branches = evaluation.get("interpretations")
    if branches:
        # Historic aggregate text may contain generated headings. Forward saved
        # branch originals instead, retaining every selected skill's output.
        result["interpretations"] = [
            {key: item.get(key) for key in ("slot", "worker", "skill", "status", "text", "limitations")}
            for item in branches
        ]
        result["interpretation"] = "\n\n".join(item["text"] for item in branches if item.get("status") == "done")
    if evaluation.get("interpretation_limitations"):
        result["interpretation_limitations"] = evaluation["interpretation_limitations"]
    result["scalar_evaluation"] = {
        k: v for k, v in evaluation.items() if isinstance(v, (int, float, bool)) or v is None
    }
    result["evidence_scope"] = {
        "omitted_text": omitted,
        "excluded": ["raw evaluation arrays", "serialized model artifacts", "per-row predictions"],
        "full_result_id": row.get("result_id"),
    }
    return result


# For a worked input to execute(), see test_final_comparison_does_not_call_model in
# ../../tests/test_report_inputs.py.
async def execute(plan, loop, run_dir, args, kwargs, invoke, read):
    directory = Path(run_dir) / "report_io"
    directory.mkdir(parents=True, exist_ok=True)
    trials = int(plan.get("trials", 1))
    query = {"run_tag": plan["run_tag"]}
    if loop is not None:
        query.update(trial_start=(loop - 1) * trials, trial_end=loop * trials)
    data = await read(kwargs["registry"], "read_results", query)
    if data.get("error") or not isinstance(data.get("results"), list):
        raise ValueError("Report evidence could not be read")
    rows = data["results"]
    if loop is None:
        # A numeric comparison is not proof that an Explanation agent ran.
        missing = []
        for row in rows:
            result_loop = int(row["trial"]) // trials + 1
            output = directory / f"loop-{result_loop}-result-{row['result_id']}-output.json"
            try:
                saved = json.loads(output.read_text())
                complete = saved.get("execution", {}).get("status") == "completed" and bool(
                    str(saved.get("output") or "").strip()
                )
            except (OSError, ValueError, TypeError, AttributeError):
                complete = False
            if not complete:
                missing.append(row["result_id"])
        from memstara.pipeline.exploration import report_block_reason

        journal_path = Path(run_dir) / "iteration_outcomes.json"
        journal = json.loads(journal_path.read_text()) if journal_path.exists() else {}
        block_reasons = {k: code for k, row in journal.items() if (code := report_block_reason(row, int(k), trials))}
        blocked = {k: journal[k]["reason"] for k in block_reasons}
        only_recorded_blocks = bool(blocked) and len(blocked) == len(journal)
        if missing or (not rows and not only_recorded_blocks):
            return "", {
                "status": "failed",
                "error": "Missing completed per-result explanations",
                "missing_result_ids": missing,
            }
        # Numbers are copied by code. No model rereads all detailed loop results.
        lines = [
            "# Recorded experiment results",
            "",
            "Each row is one saved result. AUROC is exploratory, not independent validation.",
            "",
            "| Trial (zero-based) | Result | Model | AUROC |",
            "|---|---|---|---|",
        ]
        for row in rows:
            lines.append(f"| {row['trial']} | {row['result_id']} | {row.get('model', '')} | {row.get('auc')} |")
        lines += [
            "",
            "Per-loop explanations are stored in report_io/loop-*.json.",
            "Earlier reports remain in the original checkpoint and trace. "
            "Missing reports are not successful explanations.",
        ]
        if blocked:
            lines += ["", "## Blocked hypothesis exploration"]
            lines.extend(f"- Loop {k} (blocked): {blocked[k]}" for k in sorted(blocked, key=int))
        validation = Path(run_dir) / "final_validation.json"
        if validation.exists():
            lines += [
                "",
                "## Independent validation",
                "Exact backend record; not used for tuning or candidate selection.",
                "```json",
                validation.read_text(),
                "```",
            ]
        text = "\n".join(lines)
        atomic_json(
            directory / "comparison.json",
            {
                "run_tag": plan["run_tag"],
                "blocked_insufficient_evidence": {k: blocked[k] for k in blocked if block_reasons[k] == "insufficient_evidence"},
                "blocked_no_features_selected": {k: blocked[k] for k in blocked if block_reasons[k] == "no_features_selected"},
                "results": [{k: r.get(k) for k in ("result_id", "trial", "model", "auc")} for r in rows],
            },
        )
        return text, {"status": "completed", "aggregation": "deterministic comparison of saved results; no LLM call"}
    expected = range((loop - 1) * trials, loop * trials)
    if any(r["trial"] not in expected for r in rows):
        raise ValueError("Report tool returned evidence outside the current loop")
    records = [project(r) for r in rows]
    from memstara.path_reporting import handoff as path_handoff, audit as audit_path
    for row, record in zip(rows, records, strict=True):
        provenance_input = path_handoff(plan, row)
        if provenance_input is not None:
            record["path_provenance"] = provenance_input
    from memstara.feature_evidence import attach, report_tools
    tools = report_tools(kwargs.get("tools", []))
    outputs = []
    entry = {}
    for row, record in zip(rows, records, strict=True):
        if tools:
            attach(record, row, plan, run_dir)
        prompt = json.dumps(record, ensure_ascii=False)
        # Explicit bytes budget bounds even highly token-dense Unicode before a paid call.
        if len(prompt.encode("utf-8")) > 120000:
            raise ValueError("Projected report evidence exceeds its input budget; no model request sent")
        receipt = {
            "loop": loop,
            "run_tag": plan["run_tag"],
            "result_id": record["result_id"],
            "prompt": prompt,
            "sha256": hashlib.sha256(prompt.encode()).hexdigest(),
            "original_result_sha256": hashlib.sha256(json.dumps(row, sort_keys=True, default=str).encode()).hexdigest(),
        }
        atomic_json(directory / f"loop-{loop}-result-{record['result_id']}-input.json", receipt)
        text, entry = await invoke(args[0], prompt, **{**kwargs, "tools": tools if "feature_evidence_reference" in record else []})
        path_disclosure = ({"input": record["path_provenance"],
                            "audit": audit_path(record["path_provenance"], text)}
                           if "path_provenance" in record else None)
        atomic_json(
            directory / f"loop-{loop}-result-{record['result_id']}-output.json",
            {"input_sha256": receipt["sha256"], "output": text, "execution": entry,
             **({"path_disclosure": path_disclosure} if path_disclosure is not None else {})},
        )
        if entry.get("status") != "completed" or not text.strip():
            return text, entry
        outputs.append(text)
    if not records:
        return "No completed result is available for this loop.", {"status": "failed", "error": "Missing loop evidence"}
    text = "\n\n".join(outputs)
    atomic_json(
        directory / f"loop-{loop}.json", {"loop": loop, "text": text, "result_ids": [r["result_id"] for r in records]}
    )
    return text, entry
