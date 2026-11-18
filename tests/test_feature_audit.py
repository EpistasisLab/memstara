import asyncio
import csv
import hashlib
import json
from pathlib import Path

import pytest

from memstara.pipeline import feature_audit as audit


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def fixture(tmp_path, tag="run"):
    root = tmp_path / tag
    config = {"run_tag": tag, "books": {"hypothesis": ["knowledge"]}}
    save(root / "config.json", config)
    text = "age is a recorded concept"
    origin = {
        "concept": "age",
        "packet_id": "packet",
        "source_id": "source",
        "evidence_quote": text,
        "source_text_sha256": hashlib.sha256(text.encode()).hexdigest(),
    }
    save(
        root / "question_source_packets/packet.json",
        {"run_tag": tag, "origin_wave": 0, "documents": [{"id": "source", "text": text}]},
    )
    evaluation = {
        "features": ["age"],
        "question_contract": {"origin_wave": 0, "target": "target", "concept_origins": [origin]},
        "feature_mapping": [{"column": "age", "concept": "age", "mapping_kind": "direct"}],
        "model_results": {
            "model": {"features": ["age"], "evaluation": {"replicates": [{"ml_input": {"raw_columns": ["age"]}}]}}
        },
    }
    result = {"result_id": 1, "run_tag": tag, "trial": 0, "evaluation": evaluation}
    return root, config, result


def test_saved_input_and_provenance_are_independent(tmp_path):
    root, config, result = fixture(tmp_path)
    rows, details = audit.audit_rows([result], {"run": (root, config)})
    assert rows[0]["Review verdict"] == "Compatible at label level"
    assert rows[0]["Concept OKF source check"].startswith("Verified")
    assert details[0]["actual_input_verified"]
    result["evaluation"]["model_results"]["model"]["evaluation"]["replicates"][0]["ml_input"]["raw_columns"] = [
        "different"
    ]
    rows, details = audit.audit_rows([result], {"run": (root, config)})
    assert rows[0]["Review verdict"] == "Insufficient evidence"
    assert rows[0]["Concept OKF source check"].startswith("Verified")
    assert not details[0]["actual_input_verified"]


@pytest.mark.parametrize(
    "field,value", [("run_tag", "other"), ("origin_wave", 5), ("documents", [{"id": "source", "text": "changed"}])]
)
def test_wrong_source_identity_or_hash_never_verified(tmp_path, field, value):
    root, config, result = fixture(tmp_path)
    path = root / "question_source_packets/packet.json"
    packet = audit.read(path)
    packet[field] = value
    save(path, packet)
    rows, _ = audit.audit_rows([result], {"run": (root, config)})
    assert rows[0]["Concept OKF source check"].startswith("Unverified")


def test_no_knowledge_and_missing_input_are_explicit(tmp_path):
    root, config, result = fixture(tmp_path)
    config["books"]["hypothesis"] = ["hiv-no-knowledge"]
    result["evaluation"]["question_contract"]["concept_origins"] = []
    result["evaluation"]["features"].append("unmapped")
    rows, _ = audit.audit_rows([result], {"run": (root, config)})
    assert len(rows) == 2
    assert rows[0]["Concept OKF source check"].startswith("Not applicable")
    assert rows[1]["Requested concept"] == ""
    assert rows[1]["Review verdict"] == "Insufficient evidence"


def test_packet_traversal_rejected(tmp_path):
    root, config, result = fixture(tmp_path)
    result["evaluation"]["question_contract"]["concept_origins"][0]["packet_id"] = "../secret"
    rows, _ = audit.audit_rows([result], {"run": (root, config)})
    assert "invalid" in rows[0]["Concept OKF source check"]


def test_generate_merges_lineage_preserves_history_and_is_repeatable(tmp_path, monkeypatch):
    old, old_config, first = fixture(tmp_path, "old")
    new, _, second = fixture(tmp_path, "new")
    second["result_id"] = 2
    save(new / "retry_lineage.json", {"source_run_tag": "old"})

    async def fetch(tags):
        assert tags == ["old", "new"]
        return [first, second]

    monkeypatch.setattr(audit, "fetch_results", fetch)
    before = (old / "config.json").read_bytes()
    status = asyncio.run(audit.generate(new))
    assert status["status"] == "completed" and status["result_count"] == 2
    path = new / "feature_audit/historical_mappings_core_EN.csv"
    original = path.read_bytes()
    with path.open(encoding="utf-8-sig") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 2 and list(rows[0]) == audit.HEADERS
    assert asyncio.run(audit.generate(new))["csv_sha256"] == status["csv_sha256"]
    assert path.read_bytes() == original and (old / "config.json").read_bytes() == before


def test_failure_does_not_claim_empty_success(tmp_path, monkeypatch):
    root, _, _ = fixture(tmp_path)

    async def fail(tags):
        raise RuntimeError("unavailable")

    monkeypatch.setattr(audit, "fetch_results", fail)
    status = asyncio.run(audit.generate(root))
    assert status["status"] == "failed"
    assert not (root / "feature_audit/historical_mappings_core_EN.csv").exists()


def test_status_disk_failure_returns_failure_without_aborting_analysis(tmp_path, monkeypatch):
    root, _, _ = fixture(tmp_path)

    def fail(*args, **kwargs):
        raise OSError("disk unavailable")

    monkeypatch.setattr(audit, "atomic_json", fail)
    assert asyncio.run(audit.generate(root))["status"] == "failed"


def test_missing_lineage_is_failure(tmp_path):
    root, _, _ = fixture(tmp_path)
    save(root / "retry_lineage.json", {"source_run_tag": "missing"})
    assert asyncio.run(audit.generate(root))["status"] == "failed"


def test_spreadsheet_formula_text_is_escaped(tmp_path):
    path = tmp_path / "audit.csv"
    row = dict.fromkeys(audit.HEADERS, "")
    row["Requested concept"] = ' =HYPERLINK("bad")'
    audit.write_csv(path, [row])
    with path.open(encoding="utf-8-sig") as f:
        assert next(csv.DictReader(f))["Requested concept"].startswith("'")


def test_declared_direct_does_not_turn_unknown_semantics_into_pass():
    assert audit.measurement("complex condition", "MED__DRUG")[0] == "Insufficient evidence"
    assert audit.measurement("baseline age", "CURRENT_AGE")[0] == "Insufficient evidence"
    assert audit.measurement("HIV RNA", "LAB__HCV RNA")[0] == "Incompatible"


def test_proposal_writes_header_only_without_reading_empirical_results(tmp_path, monkeypatch):
    root, config, _ = fixture(tmp_path)
    config["data_mode"] = "proposal"
    save(root / "config.json", config)

    async def unexpected(tags):
        raise AssertionError("Proposal must not query empirical results")

    monkeypatch.setattr(audit, "fetch_results", unexpected)
    status = asyncio.run(audit.generate(root))
    assert status["status"] == "completed"
    assert status["result_count"] == 0 and not status["empirical_data_available"]
    with (root / "feature_audit/historical_mappings_core_EN.csv").open(encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        assert reader.fieldnames == audit.HEADERS and list(reader) == []


def test_loop_identity_uses_origin_wave_instead_of_multi_trial_index(tmp_path):
    from memstara.combinations import STAGES

    root, config, result = fixture(tmp_path)
    config["combination_plan"] = {
        "total_loops": 2,
        "combinations": 2,
        "skills": {stage: [{"id": stage}] for stage in STAGES},
    }
    config["combination_plan"]["skills"]["hypothesis"] = [{"id": "knowledge"}, {"id": "hiv-no-knowledge"}]
    result["trial"] = 10
    result["evaluation"]["question_contract"]["origin_wave"] = 1
    result["evaluation"]["question_contract"]["concept_origins"] = []
    rows, details = audit.audit_rows([result], {"run": (root, config)})
    assert rows[0]["Pipeline"] == 2 and rows[0]["Hypothesis skill"] == "No Knowledge"
    assert details[0]["loop"] == 2 and details[0]["trial"] == 10


def recorded_paths(result, statuses):
    from memstara.path_reporting import VERSION, digest

    paths = [{"source_id": "source", "path_id": str(i), "status": status,
              "parsed_source_sha256": "saved-source-hash"} for i, status in enumerate(statuses)]
    links = [{"concept": "age", "source_id": "source", "path_id": p["path_id"],
              "status": p["status"], "validation": "source_validated_declared_use"} for p in paths]
    record = {"version": VERSION, "paths": paths, "features": [{"column": "age", "links": links}]}
    record["evidence_sha256"] = digest(record)
    result["evaluation"]["knowledge_provenance"] = {
        "run_tag": result["run_tag"], "trial": result["trial"], "path_reporting": record,
    }
    return record


@pytest.mark.parametrize('statuses,expected', [
    (['observed'], 'observed'), (['predicted'], 'predicted'), (['mixed'], 'mixed'),
    (['observed', 'predicted'], 'observed; predicted'), (['predicted', 'unknown'], 'predicted; unknown'),
])
def test_path_types_exported_without_collapsing_distinct_paths(tmp_path, statuses, expected):
    root, config, result = fixture(tmp_path)
    recorded_paths(result, statuses)
    rows, details = audit.audit_rows([result], {'run': (root, config)})
    row = rows[0]
    assert row['Path provenance types'] == expected
    links = json.loads(row['Path evidence JSON'])
    assert len(links) == len(statuses) and links == details[0]['path_links']
    assert row['Path attribution validation'] == ('unresolved' if 'unknown' in statuses else 'source_validated_declared_use')
    path = tmp_path / 'export.csv'
    audit.write_csv(path, rows)
    with path.open(encoding='utf-8-sig') as f:
        saved = next(csv.DictReader(f))
    assert json.loads(saved['Path evidence JSON']) == links


@pytest.mark.parametrize('mutation', ['run', 'trial', 'digest', 'missing', 'concept', 'column', 'path', 'conflict'])
def test_unverified_or_unrelated_paths_never_mark_feature_predicted(tmp_path, mutation):
    from memstara.path_reporting import digest

    root, config, result = fixture(tmp_path)
    record = recorded_paths(result, ['predicted'])
    provenance = result['evaluation']['knowledge_provenance']
    if mutation == 'run': provenance['run_tag'] = 'other'
    elif mutation == 'trial': provenance['trial'] = 99
    elif mutation == 'digest': record['evidence_sha256'] = 'invalid'
    elif mutation == 'missing': provenance.pop('path_reporting')
    else:
        if mutation == 'concept': record['features'][0]['links'][0]['concept'] = 'other'
        elif mutation == 'column': record['features'][0]['column'] = 'other'
        elif mutation == 'path': record['paths'] = []
        elif mutation == 'conflict': record['paths'][0]['diagnostic'] = 'conflicting annotation'
        record['evidence_sha256'] = digest({k: v for k, v in record.items() if k != 'evidence_sha256'})
    rows, _ = audit.audit_rows([result], {'run': (root, config)})
    assert rows[0]['Path provenance types'] == 'unknown'
    assert rows[0]['Path attribution validation'] == 'unresolved'


def test_no_knowledge_never_exports_graph_links(tmp_path):
    root, config, result = fixture(tmp_path)
    recorded_paths(result, ['predicted'])
    config['books']['hypothesis'] = ['hiv-no-knowledge']
    rows, _ = audit.audit_rows([result], {'run': (root, config)})
    assert rows[0]['Path provenance types'] == 'not_applicable'
    assert json.loads(rows[0]['Path evidence JSON']) == []


def test_malformed_feature_links_remain_unknown(tmp_path):
    from memstara.path_reporting import digest

    root, config, result = fixture(tmp_path)
    record = recorded_paths(result, ['predicted'])
    record['features'][0]['links'] = None
    record['evidence_sha256'] = digest({k: v for k, v in record.items() if k != 'evidence_sha256'})
    rows, _ = audit.audit_rows([result], {'run': (root, config)})
    assert rows[0]['Path provenance types'] == 'unknown'


def test_generated_csv_contains_english_path_columns(tmp_path, monkeypatch):
    root, config, result = fixture(tmp_path)
    recorded_paths(result, ['observed', 'predicted'])

    async def fetch(tags):
        return [result]

    monkeypatch.setattr(audit, 'fetch_results', fetch)
    status = asyncio.run(audit.generate(root))
    assert status['status'] == 'completed'
    assert status['csv'] == 'historical_mappings_core_EN.csv'
    with (root / 'feature_audit' / status['csv']).open(encoding='utf-8-sig') as f:
        row = next(csv.DictReader(f))
    assert row['Path provenance types'] == 'observed; predicted'
    assert json.loads(row['Path source IDs']) == ['source', 'source']
    assert json.loads(row['Path IDs']) == ['0', '1']
    assert all(not any('\uac00' <= c <= '\ud7a3' for c in value) for value in row.values())


def experiment_fixture(tmp_path, tag, experiment_id, result_id):
    runs = tmp_path / 'outputs' / 'runs'
    root, config, result = fixture(runs, tag)
    config['pipeline_id'] = experiment_id
    save(root / 'config.json', config)
    result['result_id'] = result_id
    return root, config, result


def test_experiment_csv_combines_executions_and_keeps_experiments_separate(tmp_path, monkeypatch):
    first, _, r1 = experiment_fixture(tmp_path, 'first', 'experiment17', 1)
    second, _, r2 = experiment_fixture(tmp_path, 'second', 'experiment17', 2)
    other, _, r3 = experiment_fixture(tmp_path, 'other', 'experiment18', 3)
    recorded_paths(r1, ['observed'])
    recorded_paths(r2, ['predicted'])
    save(first.parent / 'pipeline_workspace.json', [
        {'id': 'experiment17', 'number': 17, 'name': 'Experiment 17'},
        {'id': 'experiment18', 'number': 18, 'name': 'Experiment 18'},
    ])
    all_results = [r1, r2, r3]

    async def fetch(tags):
        return [r for r in all_results if r['run_tag'] in tags]

    monkeypatch.setattr(audit, 'fetch_results', fetch)
    originals = {p: p.read_bytes() for p in first.parent.glob('*/config.json')}
    status = asyncio.run(audit.generate(second))
    combined = status['experiment_audit']
    assert combined['status'] == 'completed'
    assert combined['experiment_number'] == 17
    assert combined['result_count'] == 2 and combined['mapping_rows'] == 2
    destination = tmp_path / 'outputs/experiment_feature_audits/experiment17'
    with (destination / combined['csv']).open(encoding='utf-8-sig') as f:
        rows = list(csv.DictReader(f))
    assert [r['Result ID'] for r in rows] == ['1', '2']
    assert [r['Path provenance types'] for r in rows] == ['observed', 'predicted']
    assert json.loads((destination / 'mapping_details.json').read_text())[1]['run_tag'] == 'second'
    # An older execution finishing later cannot replace the table with a subset.
    again = asyncio.run(audit.generate(first))['experiment_audit']
    assert again['csv_sha256'] == combined['csv_sha256']
    assert again['detailed_csv_sha256'] == combined['detailed_csv_sha256']
    with (destination / combined['detailed_csv']).open(encoding='utf-8-sig') as stream:
        detailed = csv.DictReader(stream)
        assert detailed.fieldnames == audit.DETAIL_HEADERS and len(detailed.fieldnames) == 32
        records = list(detailed)
    assert [r['Run tag'] for r in records] == ['first', 'second']
    assert all(r['Actual model input check'] == 'Verified' for r in records)
    assert records[0]['Question source quote'] == 'age is a recorded concept'
    assert records[0]['Models'] == 'model'
    assert records[0]['Agent mapping verdict'] == 'direct'
    assert asyncio.run(audit.generate(other))['experiment_audit']['result_count'] == 1
    assert all(p.read_bytes() == data for p, data in originals.items())


def test_experiment_audit_includes_parent_without_legacy_experiment_id(tmp_path, monkeypatch):
    old, _, r1 = fixture(tmp_path / 'outputs/runs', 'old')
    new, _, r2 = experiment_fixture(tmp_path, 'new', 'experiment17', 2)
    save(new / 'retry_lineage.json', {'source_run_tag': 'old'})

    async def fetch(tags):
        return [r for r in [r1, r2] if r['run_tag'] in tags]

    monkeypatch.setattr(audit, 'fetch_results', fetch)
    combined = asyncio.run(audit.generate(new))['experiment_audit']
    assert combined['status'] == 'completed' and combined['result_count'] == 2
    assert set(combined['run_tags']) == {'old', 'new'}


def test_experiment_export_failure_preserves_previous_csv(tmp_path, monkeypatch):
    root, _, result = experiment_fixture(tmp_path, 'run', 'experiment17', 1)

    async def fetch(tags):
        return [result]

    monkeypatch.setattr(audit, 'fetch_results', fetch)
    status = asyncio.run(audit.generate_experiment(root))
    path = Path(status['directory']) / status['csv']
    previous = path.read_bytes()
    # A malformed source prevents an unsupported claim of complete coverage.
    (root / 'retry_lineage.json').write_text('{broken')
    failed = asyncio.run(audit.generate_experiment(root))
    assert failed['status'] == 'failed'
    assert path.read_bytes() == previous


def test_cross_experiment_lineage_is_rejected(tmp_path):
    old, _, _ = experiment_fixture(tmp_path, 'old', 'experiment18', 1)
    new, _, _ = experiment_fixture(tmp_path, 'new', 'experiment17', 2)
    save(new / 'retry_lineage.json', {'source_run_tag': 'old'})
    assert asyncio.run(audit.generate_experiment(new))['status'] == 'failed'


def test_no_experiment_identity_keeps_execution_export_only(tmp_path, monkeypatch):
    root, _, result = fixture(tmp_path)

    async def fetch(tags):
        return [result]

    monkeypatch.setattr(audit, 'fetch_results', fetch)
    status = asyncio.run(audit.generate(root))
    assert status['status'] == 'completed'
    assert status['experiment_audit']['status'] == 'not_applicable'


def test_experiment_lock_serializes_concurrent_publishers(tmp_path, monkeypatch):
    root, _, result = experiment_fixture(tmp_path, 'run', 'experiment17', 1)
    active = 0
    peak = 0

    async def fetch(tags):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.05)
        active -= 1
        return [result]

    async def run():
        return await asyncio.gather(audit.generate_experiment(root), audit.generate_experiment(root))

    monkeypatch.setattr(audit, 'fetch_results', fetch)
    statuses = asyncio.run(run())
    assert peak == 1
    assert all(s['status'] == 'completed' for s in statuses)
    assert statuses[0]['csv_sha256'] == statuses[1]['csv_sha256']
