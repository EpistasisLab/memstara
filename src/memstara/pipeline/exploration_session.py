"""Shared turn, tool and checkpoint handling for a hypothesis discovery session."""

import json
from functools import partial

from memstara.pipeline.final_feature_selection import check_input_size
from memstara.pipeline.hypothesis_storage import register_proposals


class ExplorationInterrupted(RuntimeError):
    """This replicate can resume using its saved conversation and matches."""

    def __init__(self, stage, message):
        super().__init__(message)
        self.stage = stage


# Build the function signature sent to the model. The implementation that
# handles a request with this name lives in dispatch() or the final selection.
def tool(name, properties, required=()):
    return {
        "type": "function",
        "function": {
            "name": name,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": list(required),
                "additionalProperties": False,
            },
        },
    }


TEXT = {"type": "string"}
STRINGS = {"type": "array", "items": TEXT}


# Use the registration name and argument key expected by the saved experiment.
def proposal_contract(plan):
    if plan.get("hypothesis_policy", {}).get("concept_registration_tool") == "register_concepts":
        return "register_concepts", "proposals"
    return "propose_questions", "questions"


# A single registration request can contain several proposals.
def proposal_tool(schema, name="register_concepts", field="proposals"):
    return tool(name, {field: {"type": "array", "items": schema, "minItems": 1}}, [field])


REJECTED_TOOL_ARGUMENTS = "invalid_tool_arguments"


# Make one model request through Motoro and return its text and requested
# calls. Tool execution happens after the response has been checkpointed.
async def model_turn(plan, messages, *, tools=None, discovery_tools=None):
    from motoro.schemas.agent import ModelConfig
    from memstara.pipeline.motoro_transport import SingleAttemptLLMService
    from memstara.pipeline.llm import request_scope, tool_contracts, tool_observations
    from memstara.stage_models import deployment_profiles, for_stage

    config = ModelConfig(**for_stage(plan.get("stage_models") or deployment_profiles(), "hypothesis"))
    with request_scope(config.model):
        # Keep blank responses in the audit trail, but omit empty assistant turns on provider replay.
        history = [m for m in messages if m["role"] != "assistant" or m.get("tool_calls") or (m.get("content") or "").strip()]
        history = tool_observations(history)
        if tools is None:
            tools = tool_contracts(discovery_tools(plan))
        else:
            tools = tool_contracts(tools)
            check_input_size(config.model, history, tools)
        result = await SingleAttemptLLMService().complete_with_tools(config, history, tools, max_retries=0)
    if result.record.failure_reason:
        correction = json.dumps({"status": "invalid_tool_arguments"})
        return {
            "correction": correction,
            "role": "assistant",
            "content": REJECTED_TOOL_ARGUMENTS,
            "invalid_arguments": True,
            "usage_record": result.record.model_dump(mode="json", exclude={"failure_reason"}),
        }
    calls = [
        {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": json.dumps(c.arguments)}}
        for c in result.tool_calls
    ]
    return {
        "role": "assistant",
        "content": result.text,
        "usage_record": result.record.model_dump(mode="json"),
        **({"tool_calls": calls} if calls else {}),
    }


# Persist the conversation, pending calls and source progress together for resume.
async def save_state(conn, eid, state):
    await conn.execute(
        "UPDATE memstara_hypothesis_explorations SET resume_state=$2 WHERE exploration_id=$1",
        eid,
        json.dumps(state),
    )


async def process_tool(conn, run, state, plan, wave, dispatch, observe):
    """Commit a queued call, its observation and its checkpoint together."""
    pending = state["pending"]
    messages = state["messages"]
    call = pending[0]
    fn = call["function"]
    async with conn.transaction():
        try:
            async with conn.transaction():
                result = await dispatch(conn, run, plan, wave, fn["name"], json.loads(fn["arguments"]))
        except (ValueError, KeyError, TypeError):
            result = {"error": "invalid_arguments_or_concept"}
        messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result)})
        observe(state, plan, fn, result)
        # Remove the call and save progress in the same transaction as its local
        # database effects. A later turn can now use the recorded observation.
        pending.pop(0)
        await save_state(conn, run["exploration_id"], state)


async def request_turn(conn, eid, state, turns, plan, ask, *, decision=None,
                       history_override=None, tolerate_bad_request=False):
    """Reserve a discovery turn, or record a separately budgeted source decision."""
    messages = state["messages"]
    # Older checkpoints can end at this same rejected call. A tool retry needs a user turn.
    if messages[-1] == {"role": "assistant", "content": REJECTED_TOOL_ARGUMENTS}:
        messages.append({"role": "user", "content": json.dumps({"status": "invalid_tool_arguments"})})
    if decision:
        # This bounded decision is audited separately from the 15 exploration turns.
        state[f"{decision}_attempts"] = state.get(f"{decision}_attempts", 0) + 1
        state["awaiting_turn"] = decision
        await save_state(conn, eid, state)
    else:
        state["awaiting_turn"] = turns + 1
        turns = await conn.fetchval(
            """UPDATE memstara_hypothesis_explorations SET model_turns=model_turns+1, resume_state=$2
            WHERE exploration_id=$1 RETURNING model_turns""",
            eid,
            json.dumps(state),
        )
    try:
        history_messages = messages[state.get("source_start", 0):]
        if history_override is not None:
            history_messages = history_override
        response = await ask(plan, history_messages)
    except Exception as exc:
        from memstara.pipeline.failures import retryable_model_error, provider_error_details

        attempts = state.get("model_failures", 0) + 1
        retryable = retryable_model_error(exc) or isinstance(exc, (ConnectionError, TimeoutError))
        retry = attempts < 3 and turns < 15 and retryable
        state["model_failures"] = attempts if retry else 0
        state.pop("awaiting_turn")
        reason = type(exc).__name__
        history = [{"stage": decision or "model", "turn": turns,
                    "reason": reason, **provider_error_details(exc)}]
        if decision and tolerate_bad_request and history[0].get("http_status") == 400:
            state[f"{decision}_requested"] = True
            state[f"{decision}_error"] = history[0]
            await conn.execute("""UPDATE memstara_hypothesis_explorations SET error_history=error_history || $2::jsonb,
                                  resume_state=$3 WHERE exploration_id=$1""", eid, json.dumps(history), json.dumps(state))
            return turns
        await conn.execute(
            """UPDATE memstara_hypothesis_explorations SET technical_error=$2,
            error_history=error_history || $3::jsonb, resume_state=$4 WHERE exploration_id=$1""",
            eid,
            reason,
            json.dumps(history),
            json.dumps(state),
        )
        if retry:
            return turns
        raise ExplorationInterrupted("model", f"Model request interrupted ({reason})") from exc
    if decision:
        state[f"{decision}_requested"] = True
    state.pop("model_failures", None)
    state.pop("awaiting_turn")
    if usage := response.pop("usage_record", None):
        if decision:
            state[f"{decision}_usage"] = usage
        else:
            state.setdefault("model_calls", {})[str(turns)] = usage
    invalid = response.pop("invalid_arguments", False)
    correction = response.pop("correction", None)
    messages.append(response)
    if invalid and correction:
        messages.append({"role": "user", "content": correction})
    # No valid calls left is a signal to check completion. explore() still
    # checks the required source work before it may start the matcher.
    state["pending"] = list(response.get("tool_calls", []))
    state["finished"] = not state["pending"] and not invalid
    await save_state(conn, eid, state)
    return turns


class DiscoverySession:
    """One replicate. Source implementations customize reading and any required follow-up."""

    def __init__(self, conn, run, plan, wave, book, system, ask, wait):
        self.conn = conn
        self.run = run
        self.eid = run["exploration_id"]
        self.state = json.loads(run["resume_state"])
        self.plan = plan
        self.wave = wave
        self.book = book
        self.system = system
        self.ask = ask or partial(model_turn, discovery_tools=self.tools)
        self.wait = wait

    async def initialize(self):
        if "messages" not in self.state:
            initial = {"target": self.plan["y_column"], "objective": self.plan.get("question")}
            await self.start_conversation(initial)

    async def start_conversation(self, initial):
        self.state["messages"] = [{"role": "system", "content": self.system},
                                  {"role": "user", "content": json.dumps(initial, ensure_ascii=False)}]
        await save_state(self.conn, self.eid, self.state)

    def tools(self, plan):
        raise NotImplementedError

    async def dispatch(self, conn, run, plan, wave, name, args):
        raise NotImplementedError

    def turn_plan(self, turns):
        return self.plan

    def observe(self, state, plan, fn, result):
        """Sources may checkpoint additional progress from a successful read."""

    async def advance(self, plan, turns):
        """Return 'continue' or 'finished' when a source handles this iteration."""

    async def check_empty_session(self, plan, turns):
        """A source may require additional evidence before an empty session can close."""

    def incomplete_result(self):
        """Return a stop reason and details when a specific reading requirement failed."""

    async def completion_reason(self, plan, turns):
        conn, eid, state = self.conn, self.eid, self.state
        if await conn.fetchval(
            "SELECT EXISTS(SELECT FROM memstara_hypothesis_concepts WHERE exploration_id=$1)", eid
        ):
            return "agent_finished" if state.get("finished") else "turn_limit"

        messages = state["messages"]
        last = messages[-1]
        content = (last.get("content") or "").strip()
        if result := await self.check_empty_session(plan, turns):
            return None if result == "continue" else result
        prefix = "INSUFFICIENT_EVIDENCE:"
        if last["role"] == "assistant" and content.startswith(prefix) and content[len(prefix):].strip():
            return "insufficient_evidence"
        if turns >= 15:
            return "turn_limit_without_proposal"
        retries = state.get("completion_retries", 0)
        if retries >= 2:
            return "ended_without_proposal"
        messages.append({"role": "user", "content": json.dumps({"registered": 0, "turns_remaining": 15 - turns})})
        state.update(finished=False, completion_retries=retries + 1)
        await save_state(conn, eid, state)
        return None

    async def discover(self):
        """Drain saved tool requests before spending another model turn."""
        await self.initialize()
        turns = self.run["model_turns"]
        while not self.run["exploration_finished"]:
            if self.wait:
                await self.wait()
            plan = self.turn_plan(turns)
            if self.state.get("pending"):
                await process_tool(self.conn, self.run, self.state, plan, self.wave, self.dispatch, self.observe)
                continue
            if self.state.get("awaiting_turn"):
                self.state.setdefault("interrupted_turns", []).append(self.state.pop("awaiting_turn"))
                await save_state(self.conn, self.eid, self.state)
            action = await self.advance(plan, turns)
            if action == "finished":
                break
            if action == "continue":
                continue
            if self.state.get("finished") or turns >= 15:
                reason = await self.completion_reason(plan, turns)
                if reason is None:
                    continue
                await self.conn.execute(
                    """UPDATE memstara_hypothesis_explorations SET exploration_finished=TRUE,
                       stop_reason=$2 WHERE exploration_id=$1""", self.eid, reason,
                )
                break
            turns = await request_turn(self.conn, self.eid, self.state, turns, plan, self.ask)
        return self.incomplete_result()


GENERAL_KNOWLEDGE_PROPOSAL = {
    "type": "object",
    "properties": {"predictor_concepts": STRINGS, "rationale": TEXT},
    "required": ["predictor_concepts", "rationale"],
    "additionalProperties": False,
}


class ModelKnowledgeSession(DiscoverySession):
    """Only the registration tool is available in a replicate without external evidence."""

    def tools(self, plan):
        name, field = proposal_contract(plan)
        return [proposal_tool(GENERAL_KNOWLEDGE_PROPOSAL, name, field)]

    async def dispatch(self, conn, run, plan, wave, name, args):
        registration, field = proposal_contract(plan)
        if name != registration:
            return {"error": "unknown_tool"}
        return await register_proposals(conn, plan, wave, str(run["registration_writer"]), args[field])
