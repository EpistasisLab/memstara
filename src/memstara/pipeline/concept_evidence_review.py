# To trace how this module is used, follow its import in llm.py and board.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_concept_evidence_review.py
# and ../../../tests/test_okf_concept_origin.py.
"""Advisory semantic review of question concepts using their own retrieval receipts."""
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass(frozen=True)
class ReviewLayout:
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


CURRENT = ReviewLayout("concept_evidence_review", "board/concept_evidence_review", "review", "concept-evidence-review")
LEGACY = ReviewLayout("question_semantic_review", "board/question_review", "question", "question-review")
VERSION = CURRENT.version


def frozen_layout(plan):
    for layout in (CURRENT, LEGACY):
        if plan.get(layout.policy_key) == layout.version:
            return layout
    return None


def is_review_stage(stage):
    return stage.startswith(("concept-evidence-review-", "question-review-"))


STATUSES = {"supported", "partially_supported", "not_supported", "unable_to_assess"}
MAX_EVIDENCE_CHARS = 48000


def decode(value):
    for _ in range(3):
        if not isinstance(value, str):
            break
        try:
            value = json.loads(value)
        except ValueError:
            break
    return value


# For a worked input to receipt_evidence(), see
# test_only_verified_evidence_before_exact_question_submission in
# ../../../tests/test_concept_evidence_review.py.
def receipt_evidence(root, call, question_id):
    """Only tool results preceding this question's successful submission, hash verified."""
    ref = call.get("step_evidence") or {}
    path = (root / ref.get("path", "")).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("Receipt escaped execution directory")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != ref.get("sha256"):
        raise ValueError("Receipt hash mismatch")
    value = json.loads(raw)
    if any(value.get(k) != call.get(k) for k in ("run_id", "stage", "loop")):
        raise ValueError("Receipt identity mismatch")
    evidence = []
    for step in value.get("steps", []):
        payload = decode(step.get("tool_call")) or {}
        if not isinstance(payload, dict):
            continue
        for tool in payload.get("calls", [payload]):
            result = decode(tool.get("result"))
            if not isinstance(result, dict) or result.get("error"):
                continue
            name = str(tool.get("tool", "")).rsplit(".", 1)[-1]
            if name == "propose_questions" and any(
                item.get("question_id") == question_id for item in result.get("added", [])
            ):
                return evidence
            if name in {"okf_read", "okf_browse", "okf_read_random", "okf_read_literature_passage",
                                                      "okf_read_graph_path", "okf_read_predicted_edge"}:
                for doc in result.get("documents", []):
                    if isinstance(doc, dict) and isinstance(doc.get("text"), str) and doc.get("id") and not doc.get("error"):
                        evidence.append({"source_id": doc["id"], "text": doc["text"],
                                         "source_truncated": bool(doc.get("truncated")),
                                         "step_id": step.get("id"), "sequence": step.get("sequence")})
    return None


def bound_evidence(documents):
    result, remaining = [], MAX_EVIDENCE_CHARS
    for doc in documents:
        if remaining <= 0:
            break
        text = doc["text"][:min(12000, remaining)]
        result.append({**doc, "evidence_id": f"E{len(result) + 1}", "text": text,
                       "review_truncated": len(text) < len(doc["text"])})
        remaining -= len(text)
    return result


def unavailable(concepts, reason):
    return [{"concept": c, "status": "unable_to_assess", "reason": reason, "evidence": []} for c in concepts]


# Each quoted source in the assessment must resolve to evidence supplied to this reviewer.
# For a worked input to validate_response(), see
# test_verdicts_require_exact_concepts_and_real_quotes in
# ../../../tests/test_concept_evidence_review.py.
def validate_response(text, concepts, evidence):
    value = json.loads(text)
    rows = value.get("concepts") if isinstance(value, dict) else None
    if not isinstance(rows, list) or [r.get("concept") for r in rows if isinstance(r, dict)] != concepts:
        raise ValueError("Reviewer must assess each exact concept once in order")
    sources = {d["evidence_id"]: d for d in evidence}
    checked = []
    for row in rows:
        if row.get("status") not in STATUSES or not isinstance(row.get("reason"), str) or not row["reason"].strip():
            raise ValueError("Invalid semantic assessment")
        refs = row.get("evidence")
        if not isinstance(refs, list):
            raise ValueError("Missing evidence array")
        citations = []
        for ref in refs:
            doc = sources.get(ref.get("evidence_id")) if isinstance(ref, dict) else None
            quote = ref.get("quote") if isinstance(ref, dict) else None
            if not doc or not isinstance(quote, str) or not quote.strip() or quote not in doc["text"]:
                raise ValueError("Reviewer cited evidence that was not supplied")
            citations.append({"evidence_id": ref["evidence_id"], "source_id": doc["source_id"],
                              "quote": quote, "step_id": doc.get("step_id")})
        if row["status"] in {"supported", "partially_supported"} and not citations:
            raise ValueError("Support verdict requires an exact evidence quote")
        checked.append({"concept": row["concept"], "status": row["status"],
                        "reason": row["reason"], "evidence": citations})
    return checked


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


async def review_exploration(board, registry, conn, exploration, plan, wave):
    rows = await conn.fetch("""SELECT DISTINCT q.question_id, q.question_contract FROM memstara_questions q
        JOIN memstara_hypothesis_concepts c USING (question_id) WHERE c.exploration_id=$1""", exploration)
    await review_concepts(board, registry, plan, rows, wave, exploration=exploration)


# For a worked input to review_concepts(), see test_interrupted_review_is_not_replayed in
# ../../../tests/test_concept_evidence_review.py.
async def review_concepts(board, registry, plan, rows, wave, *, exploration=None):
    layout = frozen_layout(plan)
    if layout is None:
        return
    from memstara.pipeline.no_knowledge import scope
    from memstara.pipeline.question_isolation import no_external_knowledge
    from memstara.pipeline.evidence_review import save
    from memstara.pipeline.core import _ensure_agent, ModelConfig
    from memstara.stage_models import for_stage, deployment_profiles

    plan = scope(plan, wave)
    if board._TRACE_DIR is None:
        raise ValueError("Concept evidence review requires a recording directory")
    root = board._TRACE_DIR.parent
    for question in rows:
        qid = question["question_id"]
        if type(qid) is not int or qid < 1:
            raise ValueError("Invalid question identity")
        destination = root / layout.record_path(qid)
        if destination.exists():
            saved = saved_review(root / "config.json", qid, plan.get("run_tag"))
            if not saved:
                raise ValueError("Saved concept evidence review identity mismatch")
            continue
        contract = decode(question.get("question_contract")) or {}
        concepts = contract.get("predictor_concepts", [])
        record = {"version": layout.version, "run_tag": plan.get("run_tag"), "question_id": qid,
                  "loop": wave + 1, "execution_effect": "continue_with_recorded_findings",
                  "recorded_at": datetime.now(timezone.utc).isoformat(),
                  "pipeline_id": plan.get("pipeline_id"),
                  "record_path": str(destination.relative_to(root)),
                  "assessment_kind": "model_semantic_review_not_scientific_certification",
                  "status": "unable_to_assess", "concepts": [], "reviewer_run_id": None}
        if no_external_knowledge(plan):
            save(destination, {**record, "status": "not_applicable", "reason": "No Knowledge: OKF is not accessed."})
            continue
        pending = destination.with_suffix(".started.json")
        if pending.exists():
            save(destination, {**record, "concepts": unavailable(concepts,
                 "A prior review was interrupted; inspect its call records. No model call was replayed.")})
            continue
        if exploration is not None:
            writer = None
            documents = [{"source_id": o["source_id"], "text": o["evidence_quote"]}
                         for o in contract.get("concept_origins", [])]
        else:
            # Only this loop's receipt index, never the accumulated conversation history.
            candidates = {c.get("run_id"): c for c in board._CALLS if c.get("loop") == wave + 1}
            for path in sorted((root / "generation_audit" / f"loop-{wave + 1}").glob("*.json")):
                call = json.loads(path.read_text())
                candidates.setdefault(call.get("run_id"), call)
            documents, writer = None, None
            for call in candidates.values():
                stage = str(call.get("stage", ""))
                if not stage.startswith("question") or is_review_stage(stage):
                    continue
                try:
                    found = receipt_evidence(root, call, qid)
                except (OSError, ValueError, TypeError, KeyError):
                    continue
                if found is not None:
                    documents, writer = found, call
                    break
        if not documents or not concepts:
            save(destination, {**record, "concepts": unavailable(concepts,
                 "No verified pre-submission OKF text receipt was available for this question.")})
            continue
        evidence = bound_evidence(documents)
        definition = plan["prompts"][layout.prompt + ":"]
        record.update(writer_run_id=writer["run_id"] if writer else None,
                      source_receipt=writer["step_evidence"] if writer else {"exploration_id": exploration},
                      evidence=evidence, evidence_omitted=len(evidence) < len(documents),
                      reviewer_prompt_sha256=hashlib.sha256(definition["system_prompt"].encode()).hexdigest())
        save(pending, record)
        from memstara.pipeline.failures import advisory_review_stage, PipelineExecutionFailure
        from memstara.pipeline.run_ownership import RunOwnershipLost

        stage = f"{layout.stage_prefix}-{qid}"
        token = advisory_review_stage.set(stage if exploration is not None else None)
        try:
            # Give the reviewer its own agent identity. Its task below contains the saved
            # concepts and evidence excerpts from the exploration.
            agent = await _ensure_agent(
                f"memstara-{layout.stage_prefix}-{plan['run_tag']}-{qid}", **definition,
                model_config=ModelConfig(**for_stage(plan.get("stage_models") or deployment_profiles(), "question")),
                pattern_config={"execution_pattern": "reason_act"},
                memory_config={"episodic_memory_enabled": False},
            )
            prompt = json.dumps({"question_id": qid, "target": plan["y_column"], "concepts": concepts,
                                 "question_rationale": contract.get("rationale", ""), "evidence": evidence}, ensure_ascii=False)
            text, entry = await board.call_agent(agent.id, prompt, tools=[], registry=registry,
                                                stage=stage)
        except (PipelineExecutionFailure, RunOwnershipLost):
            raise
        except Exception as exc:
            if exploration is None:
                raise
            record["completed_at"] = datetime.now(timezone.utc).isoformat()
            record["concepts"] = unavailable(concepts, f"Reviewer unavailable ({type(exc).__name__})")
            save(destination, record)
            continue
        finally:
            advisory_review_stage.reset(token)
        record["reviewer_run_id"] = entry.get("run_id")
        record["completed_at"] = datetime.now(timezone.utc).isoformat()
        try:
            record["concepts"] = validate_response(text, concepts, evidence)
            record["status"] = "reviewed"
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            record["concepts"] = unavailable(concepts, f"Invalid reviewer response: {exc}")
        save(destination, record)
