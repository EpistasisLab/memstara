"""Prevent inline model instructions at message, tool and prompt construction sites."""

import ast
from pathlib import Path
import re
from string import Formatter

from memstara.guidance_text import guidance_document

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src/memstara"
MODEL_FIELDS = {
    "system_prompt",
    "user_prompt",
    "user_input",
    "instructions",
    "instruction",
    "hint",
    "guidance",
    "filter_guidance",
    "recovery_hint",
}


def sources():
    yield from PACKAGE.rglob("*.py")
    yield from (ROOT / "scripts").rglob("*.py")
    yield from (ROOT / "deployment").rglob("*.py")
    yield from (ROOT / "viewer/api").rglob("*.py")
    yield from (ROOT / "research").rglob("*.py")
    yield from (ROOT / "tests/live").rglob("*.py")


def literal(node):
    return node.value if isinstance(node, ast.Constant) else None


def assigned_values(tree):
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}

    def scope(node):
        while node in parents:
            node = parents[node]
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                break
        return node

    assignments = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign):
            for target in n.targets:
                if isinstance(target, ast.Name):
                    assignments.setdefault((scope(n), target.id), []).append(n.value)

    def resolve(name):
        local = assignments.get((scope(name), name.id), [])
        return [v for v in local if v.lineno < name.lineno] or assignments.get((tree, name.id), [])

    return resolve


def inline_prose(node, resolve=lambda name: (), seen=frozenset()):
    if node in seen:
        return False

    def inspect(child):
        return inline_prose(child, resolve, seen | {node})

    if isinstance(node, ast.Name):
        return any(inspect(value) for value in resolve(node))
    if isinstance(node, ast.JoinedStr):
        return any(
            inspect(part.value) if isinstance(part, ast.FormattedValue) else inspect(part) for part in node.values
        )
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return inspect(node.left) or inspect(node.right)
    if isinstance(node, ast.IfExp):
        return inspect(node.body) or inspect(node.orelse)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in {"format", "strip"}:
        return inspect(node.func.value)
    value = literal(node)
    return isinstance(value, str) and bool(re.search(r"[^\W\d_]+[\s:]+[^\W\d_]+|[^\W\d_]+[.!?]$", value))


def model_inputs(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            fields = {literal(k): v for k, v in zip(node.keys, node.values, strict=True)}
            names = MODEL_FIELDS | ({"content"} if "role" in fields else set())
            if "function" in fields or fields.get("type") or "parameters" in fields:
                names = names | {"description"}
            yield from (fields[k] for k in fields.keys() & names)
        elif isinstance(node, ast.keyword) and node.arg in MODEL_FIELDS | {"goal"}:
            yield node.value
        elif isinstance(node, (ast.Assign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name) and target.id.lower() in (MODEL_FIELDS - {"hint"}) | {
                    "prompt",
                    "system",
                }:
                    yield node.value
                if isinstance(target, ast.Subscript) and literal(target.slice) in MODEL_FIELDS | {"description"}:
                    yield node.value
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                name = node.func.attr
            else:
                continue
            if name in {"tool", "proposal_tool", "call_agent", "call_report", "invoke_model"} and len(node.args) >= 2:
                yield node.args[1]
            if name == "add_tool":
                yield from (k.value for k in node.keywords if k.arg == "description")


# These validators surface application exceptions directly in a model-visible tool response.
TOOL_VALIDATORS = {
    "data_allocation",
    "ml_task_inputs",
    "ml_configuration",
    "evaluation",
    "pipeline/hypothesis_storage",
    "pipeline/question_contract",
    "pipeline/question_repair",
    "pipeline/feature_selection",
    "pipeline/selection_search",
    "pipeline/concept_path_review",
    "pipeline/okf_concept_origin",
    "pipeline/context_payloads",
    "mcp_servers/ml",
    "mcp_servers/blackboard",
    "mcp_servers/data",
    "mcp_servers/okf",
    "mcp_servers/matcher",
}


def test_model_messages_and_tool_schemas_do_not_embed_prose():
    errors = []
    for path in sources():
        tree = ast.parse(path.read_text())
        resolve = assigned_values(tree)
        errors.extend(f"{path.relative_to(ROOT)}:{n.lineno}" for n in model_inputs(tree) if inline_prose(n, resolve))
        module = path.relative_to(PACKAGE).with_suffix("").as_posix() if path.is_relative_to(PACKAGE) else ""
        for node in ast.walk(tree):
            if module in TOOL_VALIDATORS:
                if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
                    errors.extend(f"{module}:{arg.lineno}" for arg in node.exc.args if inline_prose(arg, resolve))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for d in node.decorator_list:
                    if isinstance(d, ast.Call) and ast.unparse(d.func) == "mcp.tool":
                        if not any(k.arg == "description" and not inline_prose(k.value, resolve) for k in d.keywords):
                            errors.append(f"{path.name}:{node.lineno} MCP description")
    assert not errors, errors


def test_runtime_sections_exist_and_format_with_their_callers_fields():
    for path in sources():
        tree = ast.parse(path.read_text())
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
        documents = {
            target.id: guidance_document(literal(n.value.args[0]))
            for n in ast.walk(tree) if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call)
            and ast.unparse(n.value.func) == "guidance_document"
            for target in n.targets if isinstance(target, ast.Name)
        }
        for call in calls:
            lookup = call.func.value if isinstance(call.func, ast.Attribute) and call.func.attr == "format" else call
            if not isinstance(lookup, ast.Call) or not isinstance(lookup.func, ast.Name):
                continue
            if lookup.func.id not in documents or not isinstance(lookup.args[0], ast.Constant):
                continue
            template = documents[lookup.func.id](literal(lookup.args[0]))
            assert template
            if lookup is not call:
                fields = {key for _, key, _, _ in Formatter().parse(template) if key}
                assert fields == {k.arg for k in call.keywords}, (path, call.lineno)


def test_checkpoint_identifies_the_runtime_instructions(tmp_path, monkeypatch):
    from memstara.pipeline import checkpoint

    driver = tmp_path / "pipeline" / "checkpoint.py"
    monkeypatch.setattr(checkpoint, "__file__", str(driver))
    document = tmp_path / "agent_guidance" / "shared" / "worker.md"
    document.parent.mkdir(parents=True)
    from memstara.guidance_text import CONDITIONAL_MARKER
    document.write_text(CONDITIONAL_MARKER + "initial wording")
    first = checkpoint.code_hash()
    document.write_text(CONDITIONAL_MARKER + "revised wording")
    assert checkpoint.code_hash() != first


def test_conditional_sections_do_not_enter_the_initial_agent_prompt():
    from memstara.pipeline.prompts import load_prompt

    root = PACKAGE / "agent_guidance"
    assert not list(root.rglob("runtime"))
    document = "hypothesis_agent/instructions/blind_exploration"
    gate = guidance_document(document)("registration_gate")
    initial = load_prompt("board/blind_exploration")["system_prompt"]
    assert gate and gate not in initial
    assert "<!-- conditional-instructions -->" not in initial
