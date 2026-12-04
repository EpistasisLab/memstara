"""The two model decisions for one hypothesis replicate."""

import json

from memstara.agents.base import BoardAgent
from memstara.combinations import task_books
from memstara.knowledge_sources.exploration_sources import discovery_session
from memstara.pipeline.concept_feature_matching import validate_selected_columns
from memstara.pipeline.experiment_policy import final_selection_record
from memstara.pipeline.final_feature_selection import SelectionInputTooLarge, matched_candidates, save_selection
from memstara.pipeline.exploration_session import STRINGS, TEXT, tool
from memstara.pipeline import empty_selection


FINAL_FEATURE_TOOL = tool(
    "submit_final_features",
    {"columns": STRINGS, "exclusion_reason": TEXT,
     "excluded_candidate_groups": {"type": "array", "items": {
         "type": "object", "properties": {"columns": STRINGS, "reason": TEXT,
             "category": {"type": "string", "enum": list(empty_selection.CATEGORIES)}},
         "required": ["columns", "reason", "category"]}}}, ["columns"],
)


class HypothesisAgent(BoardAgent):
    stage = "hypothesis"
    one_worker_per_skill = True

    def __init__(self, conn, plan, skill, *, discovery_turn, selection_turn):
        self.conn = conn
        self.plan = plan
        self.skill = skill
        self.discovery_turn = discovery_turn
        self.selection_turn = selection_turn

    @classmethod
    def for_trial(cls, conn, plan, trial, *, discovery_turn, selection_turn):
        books = task_books(plan, trial).get(cls.stage) or [""]
        return cls(conn, plan, books[trial % len(books)], discovery_turn=discovery_turn, selection_turn=selection_turn)

    async def propose_concepts(self, run, wave, *, wait, read_source, registry):
        """Resume discovery under this replicate's frozen prompt and knowledge policy."""
        definition = self.plan["prompts"].get(f"board/hypothesis_exploration:{self.skill}")
        if not definition:
            raise ValueError("Missing frozen concept exploration prompt")
        session = discovery_session(
            self.conn, run, self.plan, wave, self.skill, definition["system_prompt"],
            self.discovery_turn, wait, read_source=read_source, registry=registry,
        )
        return await session.discover()

    def _selection_messages(self, candidates):
        plan, skill = self.plan, self.skill
        # The model sees one list of unique column names. Per-concept similarities and evidence
        # remain available in the saved matching records.
        payload = {
            "objective": plan.get("question"), "target": plan["y_column"], "hypothesis_skill": skill,
            "candidates": candidates,
        }
        selection = final_selection_record(plan["hypothesis_policy"])
        if not selection or not selection.get("prompt"):
            raise ValueError("Missing frozen final feature selection prompt")
        system = selection["prompt"]
        if skill:
            definition = plan["prompts"].get(f"board/hypothesis_exploration:{skill}", {})
            # Reuse the exact skill from discovery so the final selector evaluates candidates under
            # the same research perspective.
            body = definition.get("skill_body")
            if not body or body not in definition["system_prompt"]:
                raise ValueError("Missing the hypothesis skill used in the frozen exploration prompt")
            system = body + "\n\n" + system
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))},
        ]
        return payload, messages

    async def select_features(self, exploration_id, *, submit_tool=FINAL_FEATURE_TOOL):
        """Request a decision on the complete candidate pool and persist the accepted response."""
        candidates = await matched_candidates(self.conn, exploration_id, self.plan)
        if not candidates:
            return
        payload, messages = self._selection_messages(candidates)
        try:
            response = await self.selection_turn(self.plan, messages, tools=[submit_tool])
            rejected_usage = None
            if response.get("invalid_arguments"):
                # Motoro rejected the call before dispatch. The same frozen request can be
                # retried once without creating a second selection or altering the prompt.
                rejected_usage = response.get("usage_record") or {}
                response = await self.selection_turn(self.plan, messages, tools=[submit_tool])
        except SelectionInputTooLarge:
            raise
        except Exception as exc:
            raise ValueError(f"Final feature selection request failed ({type(exc).__name__})") from exc
        calls = response.get("tool_calls") or []
        if len(calls) != 1 or calls[0]["function"]["name"] != "submit_final_features":
            raise ValueError("Final feature selection requires one submit_final_features response")
        args = json.loads(calls[0]["function"]["arguments"])
        allowed_fields = {"columns", "exclusion_reason", "excluded_candidate_groups"}
        if not isinstance(args, dict) or "columns" not in args or args.keys() - allowed_fields:
            raise ValueError("Final feature selection requires a columns array")
        columns = validate_selected_columns(args, set(candidates), self.plan)
        decision = {"columns": columns, "input": payload, "usage_record": response.get("usage_record")}
        if rejected_usage is not None:
            decision["rejected_attempt_usage"] = rejected_usage
        reason = args.get("exclusion_reason")
        if not columns and isinstance(reason, str) and reason.strip():
            decision["exclusion_reason"] = reason.strip()
        await save_selection(self.conn, exploration_id, decision, args.get("excluded_candidate_groups", []))
