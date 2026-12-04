# To trace how this module is used, follow its import in pipeline/llm.py and pipeline/board.py.
# For concrete inputs and expected outcomes, see ../../tests/test_specialist_explanation.py and
# ../../tests/test_path_reporting.py.
"""Domain-bound Explanation handoffs, retrieval receipts and immutable reports."""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from memstara import expert_knowledge
from memstara.specialist_xai import digest
from memstara.study_skills import CATALOG

VERSION = "scoped_explanation_v1"

SKILLS = {name: item["expert"] for name, item in CATALOG["specialists"].items()}


def normalize_report_output(text: str) -> tuple[str, list[str]]:
    """Compatibility entry point: agent output must remain unchanged."""
    return text, []


def audit_citations(text: str, refs: list[str]) -> dict:
    """Record citation coverage without making it a pipeline execution gate."""
    mentioned = {
        "[" + member.strip() + "]"
        for group in re.findall(r"\[([A-Za-z0-9_.-]+:[^\]\n]+)\]", text)
        for member in group.split(";")
    }
    unsupported = sorted(mentioned - set(refs))
    warnings = []
    if not mentioned:
        warnings.append("no_citations_found")
    if unsupported:
        warnings.append("citations_not_in_retrieved_source_set")
    return {
        "status": "verified" if mentioned and not unsupported else "warning",
        "supplied_references": refs,
        "observed_citations": sorted(mentioned),
        "unsupported_citations": unsupported,
        "warnings": warnings,
    }


def freeze(books, prompts, *, reader=None):
    selected = [name for name in books.get("report", []) if name in SKILLS]
    if not selected:
        return None
    if len(selected) != len(books["report"]):
        raise ValueError("Do not mix scoped specialists and legacy Explanation skills in one run")
    from memstara.control.catalog import resolve, specialist_dir
    from memstara.specialist_xai import SKILLS as interpretation_skills

    if not books.get("interpreter") or any(s not in interpretation_skills for s in books["interpreter"]):
        raise ValueError("Expert Explanation requires recorded SHAP/LIME Interpretation skills")
    location = os.environ.get("MEMSTARA_EXPLANATION_SOURCES", "").strip()
    inline = os.environ.get("MEMSTARA_EXPLANATION_SOURCES_JSON", "").strip()
    if not location and not inline:
        from memstara.knowledge_sources.exploration_sources import provider_for
        factory = getattr(reader or provider_for({}), "expert_reader", None)
        if not factory:
            return None
        bindings = {SKILLS[name]: factory().freeze(SKILLS[name]) for name in selected}
    else:
        try:
            bindings = json.loads(inline if inline else Path(location).read_text())
        except Exception:
            raise ValueError("Cannot read the Explanation database binding configuration") from None
    if not isinstance(bindings, dict) or set(bindings) - set(SKILLS.values()):
        raise ValueError("Explanation source keys must identify configured experts")
    skills, sources = {}, {}
    for name in selected:
        expert = SKILLS[name]
        binding = bindings.get(expert)
        if not isinstance(binding, dict):
            raise expert_knowledge.KnowledgeError(f"{expert}: an explicit expert database binding is required")
        expert_knowledge.validate(binding, expert)
        item = resolve(name)
        expected = CATALOG["specialists"][name]["heading"]
        if item.get("stage") != "report" or not item["content"].lstrip().startswith(
            "# " + expected + " Explanation Skill"
        ):
            raise ValueError(f"{name}: expected current specialist Explanation instructions")
        raw = (specialist_dir(name) / item["source_file"]).read_bytes().decode("utf-8")
        if hashlib.sha256(raw.encode()).hexdigest() != item["source_hash"]:
            raise ValueError("Explanation skill changed while freezing")
        skills[name] = {
            "expert": expert,
            "source_file": item["source_file"],
            "source_text": raw,
            "source_sha256": item["source_hash"],
            "prompt": prompts[f"board/report:{name}"],
        }
        sources[expert] = dict(binding)
        if binding["kind"] == "sqlite":
            sources[expert]["path"] = str(Path(binding["path"]).resolve())
    if len(sources) == 2 and all(b["kind"] in {"sqlite", "postgres"} for b in sources.values()):
        a, b = sources.values()
        if a["database_id"] == b["database_id"]:
            raise ValueError("Each expert requires a distinct logical database identity")
        same_store = (
            a["kind"] == b["kind"]
            and a.get("path", a.get("dsn_env")) == b.get("path", b.get("dsn_env"))
            and a["table"] == b["table"]
        )
        if same_store and (
            not a.get("scope_column")
            or a.get("scope_column") != b.get("scope_column")
            or a.get("scope_value") == b.get("scope_value")
        ):
            raise ValueError("Experts sharing a table require distinct enforced domain scopes")
    return {
        "version": VERSION,
        "skills": skills,
        "bindings": sources,
        "retrieval": {"max_documents": 10, "max_excerpt_characters": 6000, "timeout_seconds": 15},
    }


def selected(snapshot, loop):
    from memstara.combinations import task_books

    books = task_books(snapshot, loop - 1) if loop is not None else snapshot.get("books", {})
    names = books.get("report", [])
    if len(names) != 1:
        raise ValueError("A specialist report requires exactly one selected Explanation skill per condition")
    return names[0] if names[0] in SKILLS else None


def receipt_path(value):
    """Allow derived-data receipts and this execution's Explanation records only."""
    from memstara.paths import output_dir

    path = Path(value).resolve()
    if path.is_relative_to(output_dir().resolve()):
        return path
    source = os.environ.get("MEMSTARA_RUN_CONFIG", "")
    if source and Path(source).is_file():
        root = Path(source).resolve().parent / "explanation_io"
        # Do not resolve root: a symlink must not enlarge the authorized boundary.
        if path.is_relative_to(root):
            return path
    raise ValueError("Specialist receipt is outside the active execution and derived-data directories")


def read_receipt(receipt):
    path = Path(receipt["path"])
    receipt_path(path)
    if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != receipt["sha256"]:
        raise ValueError("Interpretation receipt integrity mismatch")
    return json.loads(path.read_text())


# Assemble the saved analysis inputs that the explanation stage will use for this loop.
def handoffs(snapshot, rows, loop):
    from memstara.specialist_xai import handoff
    from memstara.path_reporting import handoff as path_handoff

    wanted = [row for row in rows if loop is None or row["trial"] == loop - 1]
    if not wanted:
        raise ValueError("No completed Interpretation result for this condition")
    results = []
    for row in wanted:
        if row["run_tag"] != snapshot["run_tag"]:
            raise ValueError("Interpretation result belongs to another pipeline")
        evaluation = row["evaluation"]
        if not evaluation.get("interpretations_complete") or not evaluation.get("interpretations"):
            raise ValueError("Explanation requires completed recorded specialist Interpretations")
        interpretations = []
        for item in evaluation["interpretations"]:
            if item["status"] != "done" or not item.get("text") or not item.get("specialist"):
                raise ValueError("Incomplete Interpretation cannot be explained as complete")
            payload = read_receipt(item["specialist"])
            task = payload["task"]
            value = payload["handoff"]
            actual = handoff(snapshot, task, payload["worker"])
            if (
                actual != value
                or value["source_task_id"] != row["task_id"]
                or value["trial"] != row["trial"]
                or value["run_tag"] != row["run_tag"]
                or payload.get("interpretation") != item["text"]
                or task.get("hypothesis") != row["hypothesis"]
            ):
                raise ValueError("Interpretation handoff identity or output mismatch")
            for model, data in value["models"].items():
                current = evaluation["model_results"][model]["specialist_xai"]["items"]
                ids = {
                    i["explanation_id"]
                    for i in current
                    if i["status"] == "completed" and i["method"] == value["method"]
                }
                if ids != {i["explanation_id"] for i in data["attributions"]}:
                    raise ValueError("Interpretation belongs to different model artifacts")
            interpretations.append(
                {
                    "method": value["method"],
                    "skill": value["skill"],
                    "text": item["text"],
                    "limitations": item.get("limitations", ""),
                    "receipt": item["specialist"],
                    "models": value["models"],
                }
            )
        results.append(
            {
                k: row.get(k)
                for k in ("result_id", "task_id", "trial", "hypothesis", "question_id", "hypothesis_id", "y_column")
            }
            | {"interpretations": interpretations}
            | ({"path_provenance": path_handoff(snapshot, row)}
               if snapshot.get("path_reporting_policy") == "path_provenance_v1" else {})
        )
    return results


def write_record(directory, phase, payload):
    from memstara.paired_ml import atomic

    directory = receipt_path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / f"{phase}-{digest(payload)}.json"
    if not path.exists():
        atomic(path, payload)
    from memstara.artifact_changes import changed

    changed(path)
    return {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def model_records(directory, run_id):
    """Read one agent's records; old executions retain their legacy fallback."""
    indexed = Path(directory) / "models" / hashlib.sha256(str(run_id).encode()).hexdigest()
    paths = indexed.glob("model-*.json") if indexed.is_dir() else Path(directory).glob("model-*.json")
    records = []
    for path in sorted(paths):
        value = json.loads(path.read_text())
        if value.get("run_id") == run_id:
            records.append(value)
    return records


async def prepare(snapshot, rows, loop, directory, *, feature_tool=False):
    from memstara.pipeline.ablation import enabled
    from memstara.pipeline.no_knowledge import scope

    # Apply the condition before controller-side retrieval, not just at the
    # later agent/tool boundary. The global snapshot can also contain OKF Loops.
    snapshot = scope(snapshot, (loop or 1) - 1)
    from memstara.knowledge_sources.exploration_sources import source_label
    no_okf = enabled(snapshot)
    name = selected(snapshot, loop)
    if name is None:
        return None
    policy = snapshot["specialist_explanation_policy"]
    if policy.get("version") != VERSION or name not in policy["skills"]:
        raise ValueError("Explanation policy or selected skill is not frozen")
    skill = policy["skills"][name]
    expert = SKILLS[name]
    interpretations = handoffs(snapshot, rows, loop)
    items = []
    originals = {row["result_id"]: row for row in rows}
    for row in interpretations:
        if no_okf:
            items.append(row)
            continue
        if feature_tool:
            from memstara.feature_evidence import attach
            attach(row, originals[row["result_id"]], snapshot, directory.parent)
        # Deterministic query from the same hypothesis; never another Loop's findings.
        query = row["hypothesis"]
        write_record(
            directory,
            "retrieval-request",
            {
                "run_tag": snapshot["run_tag"],
                "config_hash": snapshot["config_hash"],
                "loop": loop,
                "task_id": row["task_id"],
                "expert": expert,
                "binding": policy["bindings"][expert],
                "query": query,
            },
        )
        evidence = await expert_knowledge.retrieve(policy["bindings"][expert], query)
        items.append({**row, "knowledge": evidence})
    payload = {
        "version": VERSION,
        "run_tag": snapshot["run_tag"],
        "config_hash": snapshot["config_hash"],
        "loop": loop,
        "expert": expert,
        "skill": skill,
        "results": items,
        "binding": None if no_okf else policy["bindings"][expert],
        "knowledge_condition": source_label(snapshot),
    }
    # No credentials, connection names, or raw dataset rows are put in the model message.
    visible = {k: payload[k] for k in ("run_tag", "loop", "expert", "results")}
    visible.update(knowledge_condition=payload["knowledge_condition"], target_words=snapshot.get("explanation_words"))
    message = json.dumps(visible, ensure_ascii=False, default=str)
    payload["user_prompt"] = message
    receipt = write_record(directory, "input", payload)
    return {"payload": payload, "receipt": receipt, "prompt": message}


def finish(prepared, text, entry, directory, *, normalization=None):
    payload = prepared["payload"]
    refs = sorted(
        {
            f"[{r['knowledge']['database_id']}:{d['id']}]"
            for r in payload["results"]
            for d in r.get("knowledge", {}).get("documents", [])
        }
    )
    citation_audit = audit_citations(text, refs)
    if payload.get("knowledge_condition") == "no_okf" and not citation_audit["observed_citations"]:
        citation_audit.update(status="not_applicable", warnings=[])
    # Citation omissions and mismatches are evidence-quality warnings, not execution
    # failures. Preserve the model text and exact audit so later review can distinguish
    # a completed report from a fully source-cited report.
    if entry.get("status") != "completed" or not text.strip():
        raise ValueError("Specialist Explanation is incomplete")
    record = {
        "input": prepared["receipt"],
        "prompt": prepared["prompt"],
        "output": text,
        "execution": entry,
        "output_normalization": list(normalization or []),
        "citation_audit": citation_audit,
        "model_runtime": model_records(directory, entry.get("run_id")),
        "run_tag": payload["run_tag"],
        "config_hash": payload["config_hash"],
        "loop": payload["loop"],
        "expert": payload["expert"],
    }
    from memstara.path_reporting import audit as audit_path
    path_findings = [
        {"result_id": row.get("result_id"), "input": row["path_provenance"],
         "audit": audit_path(row["path_provenance"], text)}
        for row in payload["results"] if row.get("path_provenance") is not None
    ]
    if path_findings:
        record["path_disclosures"] = path_findings
    summary = {
        **({"path_disclosures": path_findings} if path_findings else {}),
        "expert": payload["expert"],
        "loop": payload["loop"],
        "database_ids": sorted({r["knowledge"]["database_id"] for r in payload["results"] if "knowledge" in r}),
        "knowledge_condition": payload.get("knowledge_condition", "okf"),
        "interpretation_methods": sorted({i["method"] for r in payload["results"] for i in r["interpretations"]}),
        "task_ids": [r["task_id"] for r in payload["results"]],
        "input": prepared["receipt"],
        "citations": refs,
        "citation_audit": citation_audit,
        "status": "completed",
    }
    record["provenance"] = summary
    receipt = write_record(directory, "output", record)
    return {**entry, "specialist_explanation": {**summary, "output": receipt}}


# For a worked input to assemble(), see
# test_evidence_block_finishes_report_and_is_excluded_from_retry in
# ../../tests/test_logical_experiment.py.
def assemble(snapshot, directory):
    """Assemble the logical experiment across verified immutable attempt receipts."""
    from memstara.logical_experiment import report_index, report_text
    from memstara.pipeline.checkpoint import atomic_json

    index, reports = report_index(snapshot, Path(directory).parent)
    atomic_json(Path(directory).parent / "experiment_index.json", index)
    missing = index["missing_loops"]
    text = report_text(index, reports)
    return text, {
        "status": "failed" if missing else "completed",
        "error": "Missing per-condition Explanation reports" if missing else None,
        "specialist_explanation": {
            "status": "incomplete" if missing else "completed",
            "reports": [reports[loop]["summary"] for loop in sorted(reports)],
            "logical_experiment_id": index["id"],
            "source_run_tags": [attempt["run_tag"] for attempt in index["attempts"]],
            "expected_combinations": index["expected_combinations"],
            "missing_loops": missing,
            "blocked_loops": index["blocked_loops"],
            "aggregation": "verbatim saved reports; no new LLM call",
        },
    }


async def execute(snapshot, loop, run_dir, args, kwargs, invoke, read_board_tool):
    """Prepare evidence before any paid call; remove unscoped corpus/board tools."""
    from memstara.paired_ml import atomic

    directory = Path(run_dir) / "explanation_io" if run_dir else None
    try:
        if directory is None:
            raise ValueError("Specialist Explanation needs a local run directory")
        if snapshot.get("combination_plan") and loop is None:
            return assemble(snapshot, directory)
        # Filter in storage, before MCP serializes or transports prior results.
        # This specialist's handoff contract maps Loop N to trial N - 1.
        query = {"run_tag": snapshot["run_tag"]}
        if loop is not None:
            query.update(trial_start=loop - 1, trial_end=loop)
        data = await read_board_tool(kwargs["registry"], "read_results", query)
        if data.get("error") or not isinstance(data.get("results"), list):
            raise ValueError("Could not read completed Interpretation results")
        if loop is not None and any(row.get("trial") != loop - 1 for row in data["results"]):
            raise ValueError("Explanation evidence is outside the current loop")
        from memstara.feature_evidence import report_tools
        tools = report_tools(kwargs.get("tools", []))
        prepared = await prepare(snapshot, data["results"], loop, directory, feature_tool=bool(tools))
        if not any("feature_evidence_reference" in row for row in prepared["payload"]["results"]):
            tools = []
        text, entry = await invoke(args[0], prepared["prompt"], **{**kwargs, "tools": tools})
        write_record(
            directory,
            "response",
            {"input": prepared["receipt"], "prompt": prepared["prompt"], "output": text, "execution": entry},
        )
        entry = finish(prepared, text, entry, directory)
        if loop is not None:
            atomic(
                directory / f"loop-{loop}.json",
                {"receipt": entry["specialist_explanation"]["output"], "summary": entry["specialist_explanation"]},
            )
        return text, entry
    except Exception as exc:
        # Provider execution failure already stops the pipeline; don't hide it.
        from memstara.pipeline.failures import PipelineExecutionFailure

        if isinstance(exc, PipelineExecutionFailure):
            raise
        error = str(exc) if isinstance(exc, (ValueError, expert_knowledge.KnowledgeError)) else type(exc).__name__
        value = {"status": "failed", "error": error, "specialist_explanation": {"status": "failed", "loop": loop}}
        from memstara.pipeline.board_reads import exception_details

        value["diagnostics"] = exception_details(exc)
        if directory:
            write_record(
                directory,
                "failure",
                {"run_tag": snapshot["run_tag"], "config_hash": snapshot["config_hash"], "loop": loop, **value},
            )
        return "", value


def record_model(config, context, loop):
    """Record the effective model passed to the LLM service, excluding credentials."""
    provider = getattr(config.provider, "value", str(config.provider))
    payload = {
        "run_id": context[1],
        "stage": context[2],
        "loop": loop,
        "provider": provider,
        "model": config.model,
        "settings": {name: getattr(config, name, None) for name in ("temperature", "max_tokens", "top_p")},
    }
    directory = Path(context[0]) / "explanation_io" / "models" / hashlib.sha256(str(context[1]).encode()).hexdigest()
    return write_record(directory, "model", payload)


async def preflight(snapshot, run_dir):
    """All chosen sources must be readable before provisioning or paid calls."""
    policy = (snapshot or {}).get("specialist_explanation_policy")
    if not policy:
        return
    directory = Path(run_dir) / "explanation_io"
    for binding in policy["bindings"].values():
        try:
            value = await expert_knowledge.probe(binding)
        except expert_knowledge.KnowledgeError:
            write_record(
                directory,
                "preflight",
                {
                    "status": "failed",
                    "expert": binding["expert"],
                    "database_id": binding["database_id"],
                    "config_hash": snapshot["config_hash"],
                },
            )
            raise
        write_record(directory, "preflight", {**value, "config_hash": snapshot["config_hash"]})
