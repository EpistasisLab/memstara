"""Generate an Explanation report from one frozen execution context."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from memstara.agents.base import BoardAgent
from memstara.pipeline.failures import PipelineExecutionFailure, stop_execution


@dataclass
class ExplanationAgent(BoardAgent):
    stage = "report"
    plan: dict
    loop: int | None
    run_dir: Path | None
    invoke: Callable
    read_tool: Callable
    save_report: Callable
    note: Callable

    async def generate(self, *args, **kwargs):
        from memstara.specialist_explanation import execute

        # The saved policy selects the reporting path: scoped reports, the default call, or specialist explanation.
        if not self.plan.get("specialist_explanation_policy"):
            if self.plan.get("run_tag") and self.run_dir is not None:
                from memstara.report_inputs import execute as execute_scoped_report

                return await execute_scoped_report(
                    self.plan, self.loop, self.run_dir, args, kwargs, self.generate_default, self.read_tool
                )
            return await self.generate_default(*args, **kwargs)
        text, entry = await execute(
            self.plan, self.loop, self.run_dir, args, kwargs, self.generate_default, self.read_tool,
        )
        if entry.get("status") != "completed":
            if self.run_dir:
                self.save_report(self.run_dir, text, entry)

            stop_execution(
                self.run_dir,
                "report" if self.loop is not None else "report_assembly",
                self.loop,
                RuntimeError(entry.get("error", "Specialist Explanation failed")),
                **(
                    {
                        "code": "final_report_assembly_failed",
                        "message": "Final report assembly failed. Completed analyses are retained. "
                        "Rebuild only the report; "
                        "do not rerun completed combinations.",
                    }
                    if self.loop is None
                    else {}
                ),
            )
        return text, entry

    async def generate_default(self, *args, **kwargs):
        """Retry the read-only report once and apply its frozen word target."""
        from memstara.explanation_length import refine

        words = self.plan.get("explanation_words")
        if words is not None:
            args = (args[0], json.dumps({"target_words": words, "report_input": args[1]}), *args[2:])
        for attempt in range(2):
            try:
                text, entry = await self.invoke(*args, **kwargs)
            except PipelineExecutionFailure:
                raise
            except Exception as exc:
                text, entry = "", {"status": "failed", "error": type(exc).__name__}
            # A completed call needs nonempty text before length refinement can produce the report.
            if entry.get("status") == "completed" and text.strip():

                # A length revision receives the draft and assessment; the revision call below has an empty tool list.
                async def revise(previous, assessment):
                    prompt = json.dumps({
                        "report_input": args[1],
                        "length_assessment": assessment,
                        "previous_narrative": previous,
                    })
                    return await self.invoke(args[0], prompt, **{**kwargs, "tools": []})

                return await refine(text, entry, words, revise)
            if attempt == 0:
                self.note("Report did not complete; retrying the read-only report once using saved results.")
        return text, entry
