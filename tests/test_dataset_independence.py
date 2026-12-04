"""Cross-format regression checks for study selection, model inputs and packaging."""
import ast
import os
import re
from pathlib import Path
import subprocess
import sys

import pandas as pd

from memstara.paths import PACKAGE_ROOT
from memstara.prep.table import prepare


def test_new_study_recipe_runs_without_clinical_columns():
    raw = pd.DataFrame({"batch": ["a", "b", "c"], "hours": ["7", "9", "4"], "state": ["up", "down", "up"],
                        "events": ["hot|noisy|hot", "", "quiet"]})
    recipe = {"target": "state", "labels": {"up": 0, "down": 1}, "keep": ["hours"], "numeric": ["hours"],
              "minimum": {"column": "hours", "value": 6},
              "lists": [{"column": "events", "count": "event_count", "prefix": "event", "separator": "|"}]}
    result = prepare(raw, recipe)
    assert result.to_dict("list") == {"hours": [7, 9], "event_count": [2, 0],
                                      "event_hot": [1, 0], "event_noisy": [1, 0], "state": [0, 1]}


def test_common_pipeline_does_not_import_specific_source_implementation():
    modules = (p for p in PACKAGE_ROOT.rglob("*.py")
               if "knowledge_sources" not in p.relative_to(PACKAGE_ROOT).parts
               and not (p.parent.name == "mcp_servers" and p.name.startswith("okf")))
    for path in modules:
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                targets = [f"{node.module}.{name.name}" for name in node.names]
            elif isinstance(node, ast.Import):
                targets = [name.name for name in node.names]
            else:
                continue
            assert all(not name.startswith(("memstara.knowledge_sources.okf", "memstara.mcp_servers.okf"))
                       for name in targets), (path.name, targets)


def test_installed_reader_can_import_shared_session_and_resolve_without_code_changes(tmp_path):
    metadata = tmp_path / "test_records-0.1.dist-info"
    metadata.mkdir()
    (metadata / "METADATA").write_text("Metadata-Version: 2.1\nName: test-records\nVersion: 0.1\n")
    (metadata / "entry_points.txt").write_text("[memstara.knowledge_sources]\nrecords = test_records\n")
    (tmp_path / "test_records.py").write_text(
        "from memstara.pipeline.exploration_session import ModelKnowledgeSession\n"
        "external = True\nserver = None\nread_tools = frozenset()\nbundle_env = 'MEMSTARA_RECORDS_DIR'\n"
    )
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(tmp_path), str(PACKAGE_ROOT.parent)])}
    subprocess.run([sys.executable, "-c", "from memstara.knowledge_sources.exploration_sources import provider_for; "
                    "assert provider_for({'knowledge_mode':'records'}).external"], env=env, check=True, timeout=30)


def test_document_reader_does_not_require_remote_tools_for_controller_reads():
    from memstara.knowledge_sources import text_files
    from memstara.pipeline.stage_contracts import QUESTION_INPUT_POLICY, required_tools

    roles = required_tools({"knowledge_mode": "text_files", "question_input_policy": QUESTION_INPUT_POLICY})
    assert roles["question"] == {"propose_questions"}
    assert text_files.read_tools.isdisjoint(set().union(*roles.values()))


def test_study_target_accepts_real_measurement_labels():
    from memstara.research_inputs import valid_target_name
    assert valid_target_name("Fault flag")
    assert valid_target_name("온도 이상 (%)")
    assert not valid_target_name("invalid\nlabel")

def test_executable_python_and_database_schemas_do_not_embed_study_identifiers():
    """Catch a known study leaking into a default, branch, SQL query or deployment script."""
    from memstara import blackboard, experiment_registry

    repo = PACKAGE_ROOT.parents[1]
    markers = re.compile(
        r"\b(?:HIV_DETECTABLE|CURRENT_AGE|NHANES|BMXBMI|LBXGH|RIDAGEYR|CD4|AddictionKB)\b"
        r"|resources/(?:datasets|knowledge)/hiv|addiction-kb/(?:predictions|mechanisms)|hiv-suppression/"
        r"|(?:LAB|DX|MED)__", re.I)
    violations = []
    for base in (PACKAGE_ROOT, repo / "viewer/api", repo / "deployment", repo / "scripts"):
        for path in base.rglob("*.py"):
            # Local operator files are gitignored. The OKF reader owns its corpus-specific syntax.
            parts = path.relative_to(repo).parts
            if parts[:2] == ("scripts", "local") or parts[:4] == ("src", "memstara", "knowledge_sources", "okf"):
                continue
            if path.parent == PACKAGE_ROOT / "mcp_servers" and path.name.startswith("okf"):
                continue
            tree = ast.parse(path.read_bytes())
            docs = {id(node.body[0].value) for node in ast.walk(tree)
                    if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                    and node.body and isinstance(node.body[0], ast.Expr)
                    and isinstance(node.body[0].value, ast.Constant) and isinstance(node.body[0].value.value, str)}
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
                    if match := markers.search(node.value):
                        violations.append((str(path.relative_to(repo)), node.lineno, match[0]))
    assert not violations, violations
    for sql in (blackboard.SCHEMA, experiment_registry.SCHEMA):
        assert not markers.search(sql)


def test_registration_freezes_explicit_sensor_dictionary_and_keeps_other_studies_plain(tmp_path, monkeypatch):
    from memstara.matcher.catalog import build_catalog
    from memstara.research_inputs import activate, prepare as prepare_study, register, verify_materialized
    import pytest

    dataset = tmp_path / "machine.csv"
    dataset.write_text("DX__F31__Pressure,BMI,Temp,Time,Fault\n" +
                       "".join(f"{i},{i+1},{i+2},{i+3},{i%2}\n" for i in range(30)))
    docs = tmp_path / "documents"
    docs.mkdir()
    (docs / "notes.txt").write_text("The pressure gauge was replaced.")
    monkeypatch.setenv("MEMSTARA_RESEARCH_INPUTS_DIR", str(tmp_path / "registry"))
    study = {"name": "Equipment", "dataset_path": str(dataset), "knowledge_path": str(docs),
             "target": {"column": "Fault", "positive_label": "1", "negative_label": "0"}}
    base = register(study)
    assert base["configuration"]["knowledge_mode"] == "text_files"
    dictionary = {"separator": "::", "fields": {"BMI": {"type": "sensor", "label": "Bearing motion index"}}}
    enriched = register({**study, "column_dictionary": dictionary})
    assert enriched["fingerprint"] != base["fingerprint"]
    inputs = prepare_study(enriched["id"])
    activate(inputs)
    headers = ["DX__F31__Pressure", "BMI", "Fault"]
    entries = build_catalog(headers, "Fault")
    assert [(e.feature_type, e.match_text) for e in entries] == [
        ("measurement", "dx  f31  pressure"), ("sensor", "Bearing motion index")]
    activate(prepare_study(base["id"]))
    assert build_catalog(headers, "Fault")[1].match_text == "bmi"
    (Path(inputs["root"]) / "column_dictionary.json").write_text("{}")
    with pytest.raises(ValueError, match="changed"):
        verify_materialized(inputs)


def test_sensor_identifier_resembling_a_diagnosis_is_still_searchable(fake_encoder, monkeypatch):
    from memstara.matcher.catalog import build_catalog
    from memstara.matcher.matcher import Matcher

    monkeypatch.delenv("MEMSTARA_COLUMN_DICTIONARY_PATH", raising=False)
    entries = build_catalog(["E11", "speed", "fault"], "fault")
    matcher = Matcher.build(entries, encoder=fake_encoder)
    assert [hit.feature_name for hit in matcher.match("E11", threshold=0.85).matches] == ["E11"]
