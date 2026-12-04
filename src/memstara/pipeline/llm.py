# To trace how this module is used, follow its import in board.py and hello.py.
# For concrete inputs and expected outcomes, see ../../../tests/test_paired_ml.py and
# ../../../tests/test_pricing_compat.py.
"""Experiment request policies on Motoro's public LLM methods.

The temporary transport compatibility boundary lives in motoro_transport.py.
"""

import asyncio
import copy
import json
import re
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from memstara.pipeline.archived_concept_assessment import is_archived_assessment_stage
from memstara.pipeline.motoro_transport import SingleAttemptLLMService
from memstara.pipeline.runtime import provider_policy, runtime_timeouts, TRANSPORT_RETRY_DELAYS

_options: ContextVar[dict[str, Any] | None] = ContextVar("memstara_request_options", default=None)
_installed = False


# For a worked input to record_response(), see
# test_provider_termination_evidence_excludes_response_content in
# ../../../tests/test_completion_repair.py.
def record_response(context, response, max_tokens):
    """Persist termination evidence without response text or tool arguments."""
    if not context:
        return
    choices = getattr(response, "choices", []) or []
    usage = getattr(response, "usage", None)
    from memstara.pipeline.diagnostics import request_id

    event = dict(
        at=datetime.now(UTC).isoformat(),
        run_id=context[1],
        stage=context[2],
        request_id=request_id.get(),
        response_id=getattr(response, "id", None),
        max_tokens=max_tokens,
        finish_reasons=[getattr(c, "finish_reason", None) for c in choices],
        completion_tokens=getattr(usage, "completion_tokens", None),
    )
    with (Path(context[0]) / "model_response_outcomes.jsonl").open("a") as stream:
        stream.write(json.dumps(event) + "\n")


def interpretation_saved(messages):
    """Only a successful tool receipt establishes an already committed handoff."""
    submissions = set()
    for message in messages:
        for call in message.get("tool_calls", []) or []:
            if call.get("function", {}).get("name", "").endswith("submit_result"):
                submissions.add(call.get("id"))
        if message.get("role") == "tool" and message.get("tool_call_id") in submissions:
            try:
                receipt = json.loads(message.get("content", ""))
            except (TypeError, ValueError):
                continue
            if isinstance(receipt, dict) and receipt.get("ok") is True and not receipt.get("error"):
                return True
    return False


# For a worked input to defer_question_termination(), see
# test_termination_guard_is_scoped_and_preserves_call_arguments in
# ../../../tests/test_question_submission_execution.py.
def defer_question_termination(result, tools, context):
    """Let Motoro execute requested tools before accepting a simultaneous finish.

    Motoro's ReasonAct gives its terminator priority over every other call.
    Preserve the validated calls/arguments and provider record, but defer only
    the synthetic terminator. The next turn sees real tool receipts and can
    finish or repair a rejected submission. No tool is executed here.
    """
    if not context or not context[2].startswith("question") or is_archived_assessment_stage(context[2]):
        return result
    from motoro.engine.patterns.prompts.reason_act import build_final_answer_tool

    functions = {t.get("function", {}).get("name"): t.get("function", {}) for t in tools}
    if not any(name and name.rsplit(".", 1)[-1] == "propose_questions" for name in functions):
        return result
    terminators = {name for name, function in functions.items()
                   if name and name.startswith("final_answer")
                   and function == build_final_answer_tool(name)["function"]}
    calls = getattr(result, "tool_calls", [])
    deferred = [c for c in calls if c.name in terminators]
    retained = [c for c in calls if c.name not in terminators]
    if not deferred or not retained or any(c.name not in functions for c in retained):
        return result
    from memstara.pipeline.continuation_review import record
    from memstara.pipeline.diagnostics import call_loop

    loop = call_loop.get()
    identity = {"run_id": context[1], "loop": loop, "stage": context[2]}
    if isinstance(loop, int) and loop > 0:
        identity["wave"] = loop - 1
    record(context[0], identity,
           "question_final_answer_deferred", decision="execute_requested_tools_before_completion",
           retained_call_ids=[c.id for c in retained], deferred_call_ids=[c.id for c in deferred],
           tools=[c.name for c in retained],
           notice="Dispatch decision only; question persistence requires a tool receipt and bank read-back")
    adjusted = copy.copy(result)
    adjusted.tool_calls = retained
    return adjusted


def record_repair_recovery(context, files, attempt):
    """Close repair receipts only after a usable, validated turn is returned."""
    if not context:
        return
    from memstara.pipeline.diagnostics import call_loop

    for filename in sorted(files):
        with (Path(context[0]) / filename).open("a") as stream:
            stream.write(
                json.dumps(
                    dict(
                        at=datetime.now(UTC).isoformat(),
                        run_id=context[1],
                        stage=context[2],
                        loop=call_loop.get(),
                        attempt=attempt,
                        max_attempts=6,
                        state="recovered",
                        recovery_scope="model_turn",
                        scientific_acceptance="requires_tool_receipt",
                    )
                )
                + "\n"
            )


# For a worked input to request_options(), see
# test_long_context_deadlines_and_request_scope_are_consistent in
# ../../../tests/test_pipeline_compatibility.py.
def request_options(kwargs):
    options = _options.get()
    if options is None:
        return kwargs
    import httpx

    result = {**kwargs, "num_retries": 0, "max_retries": 0}
    # Motoro's capability table may lag the installed provider adapter. Use the
    # same local capability check as that adapter, including trial overrides.
    model = kwargs.get("model", "")
    if "claude" in model.lower():
        from litellm.llms.anthropic.common_utils import AnthropicModelInfo

        if not AnthropicModelInfo._supports_sampling_params(model):
            removed = {key: result.pop(key) for key in ("temperature", "top_p", "top_k") if key in result}
            if removed:
                from memstara.pipeline.diagnostics import call_context

                context = call_context.get()
                if context:
                    with (Path(context[0]) / "model_request_adjustments.jsonl").open("a") as stream:
                        stream.write(
                            json.dumps(
                                dict(
                                    at=datetime.now(UTC).isoformat(),
                                    stage=context[2],
                                    run_id=context[1],
                                    model=model,
                                    omitted_sampling_parameters=removed,
                                    reason="Installed Anthropic adapter disables sampling parameters",
                                )
                            )
                            + "\n"
                        )
    if runtime_timeouts(kwargs.get("model", "")):
        result["timeout"] = httpx.Timeout(1800, connect=15, read=1800, write=60, pool=15)
    if "max_tokens" in options:
        result["max_tokens"] = max(kwargs.get("max_tokens") or 0, options["max_tokens"])
        result["extra_body"] = {**(kwargs.get("extra_body") or {}), **options["extra_body"]}
    return result


# For a worked input to request_scope(), see
# test_long_context_deadlines_and_request_scope_are_consistent in
# ../../../tests/test_pipeline_compatibility.py.
@contextmanager
def request_scope(model):
    global _installed
    if not _installed:
        import litellm
        from litellm.integrations.custom_logger import CustomLogger

        class RequestPolicy(CustomLogger):
            async def async_log_success_event(self, kwargs, response_obj, start_time, end_time):
                from memstara.pipeline.diagnostics import call_context

                record_response(call_context.get(), response_obj, kwargs.get("max_tokens"))

            async def async_pre_call_deployment_hook(self, kwargs, call_type):
                from memstara.pipeline.run_ownership import await_ownership

                await await_ownership()
                from memstara.pipeline.diagnostics import call_context
                from memstara.pipeline.failures import ensure_not_failed

                context = call_context.get()
                if _options.get() is not None and context:
                    ensure_not_failed(context[0])
                return request_options(kwargs)

        litellm.callbacks.append(RequestPolicy())
        _installed = True
    options = provider_policy(model)
    from memstara.pipeline.diagnostics import call_context

    context = call_context.get()
    if "stage_reasoning_effort" in options and context and context[2].startswith("report"):
        options["extra_body"]["reasoning_effort"] = options["stage_reasoning_effort"]["report"]
    token = _options.set(options)
    try:
        yield
    finally:
        _options.reset(token)


# For a worked input to tool_contracts(), see test_tool_schema_retains_field_names_without_prose
# in ../../../tests/test_tool_argument_repair.py.
def tool_contracts(tools):
    """Keep executable JSON schemas, including fields literally named 'description'."""
    def schema(value):
        if isinstance(value, list):
            return [schema(item) for item in value]
        if not isinstance(value, dict):
            return value
        result = {}
        for key, item in value.items():
            if key in ("properties", "$defs", "definitions", "patternProperties", "dependentSchemas"):
                result[key] = {name: schema(field) for name, field in item.items()}
            elif key in ("items", "prefixItems", "contains", "anyOf", "oneOf", "allOf", "additionalProperties",
                          "propertyNames", "unevaluatedProperties", "unevaluatedItems", "if", "then", "else", "not"):
                result[key] = schema(item)
            elif key not in ("description", "$comment", "examples"):
                result[key] = item
        return result

    result = []
    for tool in tools:
        function = tool.get("function")
        if function is None:
            result.append(tool)
            continue
        contract = {key: value for key, value in function.items() if key != "description"}
        if "parameters" in contract:
            contract["parameters"] = schema(contract["parameters"])
        result.append({**tool, "function": contract})
    return result


def _receipt_for_model(receipt):
    """Project operational envelopes; source documents and measured values stay data."""
    if not isinstance(receipt, dict):
        return receipt
    result = {key: value for key, value in receipt.items() if key not in {
        "action", "guidance", "filter_guidance", "instructions", "hint", "next_action",
    }}
    error = result.get("error")
    if isinstance(error, str) and error and not re.fullmatch(r"[a-z][a-z_0-9]*", error):
        result["error"] = result.get("code") or result.get("error_type") or "tool_request_failed"
    # Validation receipts can originate in an MCP server, a local controller
    # or an older saved turn. Only their identifiers and outcomes are model data.
    for key in ("rejected", "findings"):
        if not isinstance(result.get(key), list):
            continue
        projected = []
        for row in result[key]:
            if not isinstance(row, dict):
                projected.append({"code": "invalid_submission"})
                continue
            record = {k: v for k, v in row.items() if k in {
                "code", "status", "column", "concept", "index", "proposal_index",
                "source_id", "path_id", "packet_id", "question_id", "retryable",
            }}
            if "reason" in row:
                record["reason"] = record.get("code") or "invalid_submission"
            projected.append(record or {"code": "invalid_submission"})
        result[key] = projected
    # Only recurse into known receipt containers. Corpus metadata and source
    # text can legitimately contain fields named "action" or "instructions".
    for key in ("row_results", "document_results", "evidence_review", "validation"):
        value = result.get(key)
        if isinstance(value, dict):
            result[key] = _receipt_for_model(value)
        elif isinstance(value, list):
            result[key] = [_receipt_for_model(row) for row in value]
    if isinstance(result.get("documents"), list):
        result["documents"] = [
            _receipt_for_model(doc) if isinstance(doc, dict) and doc.get("error") else doc
            for doc in result["documents"]
        ]
    return result


# This projection controls which parts of a tool result the next model call sees. The stored
# observation is the place to look for the original result.
# For a worked input to tool_observations(), see test_server_assembles_parameters_before_fit in
# ../../../tests/test_paired_ml.py.
def tool_observations(messages):
    """Keep raw tool receipts in the audit log and project before context paging."""
    projected = []
    for message in messages:
        content = message.get("content")
        if message.get("role") == "tool":
            try:
                receipt = json.loads(content)
            except (ValueError, TypeError):
                message = {**message, "content": '{"error":"unstructured_tool_result"}'}
            else:
                if isinstance(receipt, list):
                    result = [_receipt_for_model(row) for row in receipt]
                elif isinstance(receipt, dict):
                    result = _receipt_for_model(receipt)
                else:
                    result = {"error": "unstructured_tool_result"}
                if result != receipt:
                    message = {**message, "content": json.dumps(result, ensure_ascii=False)}
        projected.append(message)
    return projected


# For a worked input to provider_messages(), see test_content_blocks_and_images_remain_in_order in
# ../../../tests/test_pipeline_compatibility.py.
def provider_messages(messages, model):
    from motoro.engine.patterns.prompts.reason_act import REASON_ACT_SYSTEM_PROMPT

    # Motoro owns the action loop. Its stable prefix wraps the registered
    # Markdown and goal in additional prose before each native tool request.
    if messages and messages[0] == {"role": "system", "content": REASON_ACT_SYSTEM_PROMPT}:
        original = []
        for index, message in enumerate(messages[1:], 1):
            if message.get("role") != "system":
                original.extend(messages[index:])
                break
            content = message.get("content", "")
            if content.startswith("Agent instructions: "):
                original.append({"role": "system", "content": content.removeprefix("Agent instructions: ")})
            elif content.startswith("Goal: "):
                goal = content.removeprefix("Goal: ").split("\n\n", 1)[0]
                if goal != "sandbox-hello":  # Smoke-test identifier, not a role instruction.
                    original.append({"role": "system", "content": goal})
        messages = original
    messages = tool_observations(messages)
    if not model.lower().rsplit("/", 1)[-1].startswith("qwen"):
        return list(messages)
    end = 0
    while end < len(messages) and messages[end].get("role") == "system":
        end += 1
    if end < 2:
        return list(messages)
    contents = [m["content"] for m in messages[:end]]
    if all(isinstance(c, str) for c in contents):
        content = "\n\n".join(contents)
        return [{"role": "system", "content": content}, *messages[end:]]
    else:
        blocks: list[dict[str, Any]] = []
        for item in contents:
            blocks.extend([{"type": "text", "text": item}] if isinstance(item, str) else item)
    return [{"role": "system", "content": blocks}, *messages[end:]]


# For a worked input to with_current_assignment(), see
# test_live_assignment_survives_missing_history_and_duplicate_claim in
# ../../../tests/integration/test_postgres.py.
async def with_current_assignment(messages, worker, run_tag):
    """Pin live ownership outside the bounded tool history on every board-worker request."""
    if not run_tag or not re.fullmatch(r"(data|ml|interpret)#[1-9][0-9]*", worker):
        return messages
    import asyncpg
    from memstara.blackboard import dsn

    conn = await asyncpg.connect(dsn(), timeout=10)
    try:
        task_id = await conn.fetchval(
            "SELECT task_id FROM memstara_blackboard WHERE run_tag=$1 AND claimed_by=$2 "
            "AND task_type=$3 AND status='in_progress' ORDER BY task_id LIMIT 1",
            run_tag, worker, worker.split("#")[0], timeout=10,
        )
    finally:
        await conn.close()
    if task_id is None:
        return messages
    from memstara.evaluation import active_plan

    assignment = {"task_id": task_id}
    if not (worker.startswith("data#") and (active_plan() or {}).get("data_worker_binding") == "controller_v1"):
        assignment["worker"] = worker
    return [*messages, {"role": "user", "content": json.dumps({"current_assignment": assignment})}]


async def request_ready(context):
    """Respect user pause, another worker's failure, and execution ownership."""
    from memstara.pipeline.failures import ensure_not_failed
    from memstara.pipeline.run_ownership import await_ownership

    await await_ownership()
    if context:
        while True:
            ensure_not_failed(context[0])
            if not (Path(context[0]) / "pause.request").exists():
                break
            await asyncio.sleep(0.25)
            await await_ownership()


def record_retry(context, loop, state, attempt, error=None, delay=0):
    """Retain retry evidence without prompts, arguments, endpoints or credentials."""
    if not context:
        return
    from memstara.pipeline.failures import provider_error_details
    from memstara.pipeline.diagnostics import request_id

    record = dict(
        at=datetime.now(UTC).isoformat(),
        run_id=context[1],
        stage=context[2],
        loop=loop,
        request_id=request_id.get(),
        state=state,
        attempt=attempt,
        max_attempts=6,
        delay_seconds=delay,
        error_type=type(error).__name__ if error else None,
        **provider_error_details(error),
    )
    with (Path(context[0]) / "model_retries.jsonl").open("a") as stream:
        stream.write(json.dumps(record) + "\n")
    print(f"Model request · {context[2]} · {state} · attempt {attempt}/6", flush=True)


class PipelineLLMService(SingleAttemptLLMService):
    # The board creates a fresh service for each worker invocation. Count engine
    # turns outside the transport/validation retries and the rolling message window.
    _interpretation_turn = 0
    _interpretation_task_id = None

    def _interpretation_submission(self, context, history, tools):
        if not context or not re.fullmatch(r"interpret#[1-9][0-9]*", context[2]):
            return None
        self._interpretation_turn += 1
        if interpretation_saved(history):
            self._interpretation_task_id = None
            return None
        claim_ids = {
            call["id"] for m in history for call in m.get("tool_calls", []) if call.get("id")
            if call.get("function", {}).get("name", "").endswith("claim_task")
        }
        for message in history:
            if message.get("role") != "tool" or message.get("tool_call_id") not in claim_ids:
                continue
            try:
                claim = json.loads(message["content"])
            except (TypeError, ValueError):
                continue
            if isinstance(claim, dict) and claim.get("claimed_by") == context[2] and type(claim.get("task_id")) is int:
                self._interpretation_task_id = claim["task_id"]
        # Reserve the final five of the standard fifteen turns for submission,
        # validation feedback and acknowledgement.
        if self._interpretation_turn < 11 or self._interpretation_task_id is None:
            return None
        return next((t for t in tools if t["function"]["name"].endswith("submit_result")), None)

    async def _request(self, method, config, messages, *args, **kwargs):
        from memstara.pipeline.diagnostics import call_context, call_loop, request_id, record_event
        from memstara.pipeline.failures import stop_execution, retryable_model_error

        if getattr(method, "__name__", "") in ("complete", "complete_with_tools"):
            kwargs["max_retries"] = 0
        context = call_context.get()
        prepared = provider_messages(messages, config.model)
        from memstara.evaluation import active_plan
        from memstara.pipeline.context_payloads import enabled, prepare

        # A text-only stage cannot retrieve omitted evidence. Preserve its input.
        tools = args[0] if args and isinstance(args[0], list) else kwargs.get("tools", [])
        if (
            context
            and enabled(active_plan())
            and (
                any("read_context_payload" in json.dumps(tool, default=str) for tool in tools)
                or (context[2].startswith("interpret") and len(tools) == 1
                    and tools[0].get("function", {}).get("name", "").endswith("submit_result"))
            )
        ):
            prepared = prepare(prepared, context)
        if context and context[2] == "report":
            from memstara.evaluation import active_plan

            if (active_plan() or {}).get("specialist_explanation_policy"):
                from memstara.specialist_explanation import record_model

                record_model(config, context, call_loop.get())
        base_messages = prepared
        with request_scope(config.model):
            attempt = 0
            resumed_from = None
            while attempt < 6:
                await request_ready(context)
                if context:
                    prepared = await with_current_assignment(base_messages, context[2], (active_plan() or {}).get("run_tag"))
                identity_token = request_id.set(str(uuid4()))
                started = time.monotonic()
                provider = getattr(getattr(config, "provider", None), "value", getattr(config, "provider", None))
                record_event(
                    context,
                    "started",
                    attempt=attempt + 1,
                    resumed_from_request_id=resumed_from,
                    operation=getattr(method, "__name__", "completion"),
                    model=config.model,
                    provider=provider,
                    message_count=len(prepared),
                    context_payload_policy=(active_plan() or {}).get("context_payload_policy"),
                    message_characters_before=len(json.dumps(messages, default=str)),
                    message_characters_after=len(json.dumps(prepared, default=str)),
                    requested_max_tokens=getattr(config, "max_tokens", None),
                    timeout_policy=runtime_timeouts(config.model),
                )
                from memstara.pipeline.request_evidence import save

                input_evidence = save(
                    context,
                    "input",
                    {
                        "messages": prepared,
                        "arguments": args,
                        "options": kwargs,
                        "model": config.model,
                        "provider": provider,
                        "temperature": getattr(config, "temperature", None),
                        "configured_max_tokens": getattr(config, "max_tokens", None),
                    },
                )
                record_event(context, "input_saved" if input_evidence else "input_unavailable", evidence=input_evidence)
                from memstara.cost_accounting import record_attempt
                from memstara.pipeline.request_pause import invoke, RequestPaused, mark_waiting

                try:
                    if context:
                        from memstara.evaluation import active_plan
                        from memstara.stage_models import validate_call

                        validate_call(config, context[2], active_plan())
                    # Provider-level HTTP timeouts may be inactivity timers, and some
                    # adapters ignore them. Bound the whole awaited request as well so
                    # a dropped connection cannot leave the driver/checkpoint active
                    # indefinitely. Keep this per-attempt limit aligned with the
                    # frozen runtime policy; the existing bounded retry loop owns
                    # recovery and records each timed-out attempt.
                    # The application enforces provider deadlines independently of
                    # Motoro's outer wall-clock wrappers, which include user pause.
                    call_timeout = runtime_timeouts(config.model).get("llm_call_timeout_seconds", 120)
                    if call_timeout:
                        async with asyncio.timeout(call_timeout):
                            result = await invoke(
                                lambda: method(config, copy.deepcopy(prepared), *args, **kwargs), context
                            )
                    else:
                        result = await invoke(lambda: method(config, copy.deepcopy(prepared), *args, **kwargs), context)
                except RequestPaused:
                    record_event(
                        context,
                        "cancelled",
                        duration_seconds=time.monotonic() - started,
                        reason="user_pause",
                        provider_outcome="unknown",
                        resume_policy="fresh_model_request_v1",
                    )
                    record_attempt(context, call_loop.get(), config, interrupted=True)
                    resumed_from = request_id.get()
                    mark_waiting(True)
                    try:
                        await request_ready(context)
                    finally:
                        mark_waiting(False)
                    record_event(context, "resume_requested", resume_policy="fresh_model_request_v1")
                    continue  # A user pause does not consume a transport retry.
                except Exception as exc:
                    from memstara.pipeline.failures import provider_error_details, exception_chain

                    record_event(
                        context,
                        "failed",
                        duration_seconds=time.monotonic() - started,
                        error_types=[type(e).__name__ for e in exception_chain(exc)],
                        retryable=retryable_model_error(exc),
                        failure_evidence=save(
                            context,
                            "failure",
                            {
                                "error_types": [type(e).__name__ for e in exception_chain(exc)],
                                **provider_error_details(exc),
                            },
                        ),
                        **provider_error_details(exc),
                    )
                    record_attempt(context, call_loop.get(), config, error=True)
                    retryable = retryable_model_error(exc)
                    if retryable and attempt < len(TRANSPORT_RETRY_DELAYS):
                        delay = TRANSPORT_RETRY_DELAYS[attempt]
                        record_retry(context, call_loop.get(), "retry_wait", attempt + 1, exc, delay)
                        await asyncio.sleep(delay)
                        attempt += 1
                        continue
                    if retryable:
                        record_retry(context, call_loop.get(), "exhausted", attempt + 1, exc)
                    if context:
                        stop_execution(context[0], context[2], call_loop.get(), exc)
                    raise
                except asyncio.CancelledError:
                    record_event(context, "cancelled", duration_seconds=time.monotonic() - started)
                    raise
                else:
                    record = getattr(result, "record", None)
                    if record is None and isinstance(result, tuple):
                        record = next((v for v in result if hasattr(v, "cost_estimate")), None)
                    record_attempt(context, call_loop.get(), config, record)
                    record_event(
                        context,
                        "completed",
                        duration_seconds=time.monotonic() - started,
                        output_evidence=save(context, "output", result),
                        response_model=getattr(record, "model", None),
                        prompt_tokens=getattr(record, "prompt_tokens", None),
                        completion_tokens=getattr(record, "completion_tokens", None),
                    )
                    if attempt:
                        record_retry(context, call_loop.get(), "recovered", attempt + 1)
                finally:
                    request_id.reset(identity_token)
                # A response may win the race with Pause. Keep its receipt and
                # output, but do not let Motoro execute its next tool until Resume.
                if context and (Path(context[0]) / "pause.request").exists():
                    from memstara.evaluation import active_plan

                    if (active_plan() or {}).get("pause_policy") in (
                        "fresh_model_request_v1",
                        "fresh_request_and_ml_restart_v2",
                    ):
                        mark_waiting(True)
                        try:
                            await request_ready(context)
                        finally:
                            mark_waiting(False)
                return result

    async def complete(self, config, messages, *args, **kwargs):
        return await self._request(super().complete, config, messages, *args, **kwargs)

    async def complete_text(self, config, messages, *args, **kwargs):
        return await self._request(super().complete_text, config, messages, *args, **kwargs)

    async def complete_with_tools(self, config, messages, tools, *args, **kwargs):
        # Motoro can return a completion with no tool calls and a validation
        # failure in its record. Returning it unchanged makes the agent appear
        # completed even though its proposed action never ran. Own this repair
        # loop separately from transport retries; never replay executed tools.
        from memstara.pipeline.diagnostics import call_context, call_loop
        from memstara.pipeline.failures import stop_execution

        registered_tools = tools
        tools = tool_contracts(tools)
        history = copy.deepcopy(messages)
        required_submission = self._interpretation_submission(call_context.get(), history, tools)
        if required_submission:
            tools = [required_submission]
            history.append({"role": "user", "content": json.dumps({
                "evidence_collection": "complete", "task_id": self._interpretation_task_id,
                "worker": call_context.get()[2],
            })})
        pending_repairs = set()
        current_config = config
        for attempt in range(6):
            result = await self._request(super().complete_with_tools, current_config, history, tools, *args, **kwargs)
            context = call_context.get()
            record = getattr(result, "record", None)
            limit = max(getattr(current_config, "max_tokens", 4096), provider_policy(config.model).get("max_tokens", 0))
            capped = (getattr(record, "completion_tokens", 0) or 0) >= limit
            empty_interpretation = (
                context
                and context[2].startswith("interpret")
                and not getattr(result, "tool_calls", [])
                and not getattr(result, "text", "").strip()
                and not interpretation_saved(history)
            )
            if capped or empty_interpretation:
                pending_repairs.add("model_completion_repairs.jsonl")
                # This completion has not reached Motoro's tool executor. Reissue
                # only this uncommitted turn, retaining every earlier tool receipt.
                next_limit = min(limit * 2, max(16384, getattr(config, "max_tokens", 4096)))
                event = dict(
                    at=datetime.now(UTC).isoformat(),
                    stage=context[2] if context else None,
                    run_id=context[1] if context else None,
                    attempt=attempt + 1,
                    max_attempts=6,
                    reason="output_limit" if capped else "empty_interpretation",
                    max_tokens=limit,
                    next_max_tokens=next_limit,
                    state="retry" if attempt < 5 else "exhausted",
                )
                if context:
                    with (Path(context[0]) / "model_completion_repairs.jsonl").open("a") as stream:
                        stream.write(json.dumps(event) + "\n")
                if attempt == 5:
                    message = "The model did not finish a usable response within the bounded output-repair budget."
                    if context:
                        stop_execution(
                            context[0],
                            context[2],
                            call_loop.get(),
                            ValueError(message),
                            code="model_output_incomplete",
                            message=message,
                        )
                    raise ValueError(message)
                current_config = copy.copy(current_config)
                current_config.max_tokens = next_limit
                history.append({"role": "user", "content": json.dumps({
                    "previous_response": event["reason"], "executed": False,
                })})
                continue
            reason = getattr(getattr(result, "record", None), "failure_reason", None)
            if required_submission and not reason:
                calls = getattr(result, "tool_calls", [])
                if len(calls) != 1 or calls[0].name != required_submission["function"]["name"]:
                    reason = "tool_args_schema_invalid: this turn requires exactly one submit_result call"
            if not reason:
                record_repair_recovery(context, pending_repairs, attempt + 1)
                return defer_question_termination(result, registered_tools, context)
            repairable = any(code in reason for code in ("tool_args_schema_invalid", "tool_args_parse_error"))
            pending_repairs.add("tool_argument_repairs.jsonl")
            context = call_context.get()
            if context:
                with (Path(context[0]) / "tool_argument_repairs.jsonl").open("a") as stream:
                    stream.write(
                        json.dumps(
                            dict(
                                at=datetime.now(UTC).isoformat(),
                                run_id=context[1],
                                stage=context[2],
                                loop=call_loop.get(),
                                attempt=attempt + 1,
                                max_attempts=6,
                                state="retry" if repairable and attempt < 5 else "exhausted",
                            )
                        )
                        + "\n"
                    )
            if not repairable or attempt == 5:
                message = (
                    "The model did not produce a valid tool call. Further execution was "
                    "stopped; inspect the saved tool-argument validation trace."
                )
                if context:
                    stop_execution(
                        context[0],
                        context[2],
                        call_loop.get(),
                        ValueError("Tool argument validation failed"),
                        code="tool_argument_validation",
                        message=message,
                    )
                raise ValueError(message)
            history.append({"role": "user", "content": json.dumps({
                "tool_call_status": "tool_args_parse_error" if "tool_args_parse_error" in reason else "tool_args_schema_invalid", "executed": False,
            })})
