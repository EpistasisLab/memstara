# This test imports local code from ../src/memstara/operational.py and
# ../src/memstara/stage_models.py.
# Cases include "container addresses and secret separation" and "docker preflight never rewrites
# persisted service settings".
# Some cases replace module.resolve and module.Path with test doubles; follow those substitutions
# when interpreting the assertions.
"""Configuration parity and credential separation for the Docker entrypoints."""

from pathlib import Path
import json

import pytest

from memstara.container_config import ConfigurationError, derive
from memstara.operational import resolve


def configuration(tmp_path):
    (tmp_path / "outputs").mkdir(exist_ok=True)
    (tmp_path / "cache").mkdir(exist_ok=True)
    (tmp_path / "user-inputs").mkdir(exist_ok=True)
    file = tmp_path / ".env"
    file.write_text("""MEMSTARA_DATABASE_URL=postgresql://boardowner:p%40ss%24%27@127.0.0.1:15541/boarddb
MOTORO_DATABASE_URL=postgresql+asyncpg://runtimeowner:pass@127.0.0.1:15542/runtimedb
MEMSTARA_VIEWER_DSN=postgresql://reader:readpass@127.0.0.1:15541/boarddb
CORE_VIEWER_DSN=postgresql://reader:readpass@127.0.0.1:15542/runtimedb
MOTORO_REDIS_URL=redis://127.0.0.1:15391/2
MEMSTARA_LLM_PROVIDER=openai
MEMSTARA_LLM_MODEL=test-model
OPENAI_API_KEY=TEST_SECRET_SENTINEL
MEMSTARA_WEB_PORT=15999
MEMSTARA_INPUTS_DIR=user-inputs
""")
    from memstara.stage_models import AGENT_ROLES
    with file.open('a') as stream:
        for role in AGENT_ROLES:
            stream.write(f'MEMSTARA_{role.upper()}_PROVIDER=openai\nMEMSTARA_{role.upper()}_MODEL=test-model\n')
    return resolve({}, file=file)[0]


def test_container_addresses_and_secret_separation(tmp_path):
    values = configuration(tmp_path)
    groups = derive(values, root=tmp_path)
    assert groups["board"]["POSTGRES_PASSWORD"] == "p@ss$'"
    assert groups["control"]["MEMSTARA_DATABASE_URL"] == "postgresql://boardowner:p%40ss%24%27@board:5432/boarddb"
    assert groups["control"]["MOTORO_REDIS_URL"] == "redis://redis:6379/2"
    assert groups["control"]["MEMSTARA_WEB_PORT"] == "15999"
    assert groups["control"]["MEMSTARA_CONTROL_PORT"] == "8072"
    assert "TEST_SECRET_SENTINEL" not in json.dumps(groups["api"])
    assert "boardowner" not in json.dumps(groups["api"])
    assert groups["api"]["MEMSTARA_VIEWER_DSN"].endswith("@board:5432/boarddb")
    assert values["MEMSTARA_DATABASE_URL"].endswith("@127.0.0.1:15541/boarddb")


@pytest.mark.parametrize('mode', ['empty', 'missing_key', 'placeholder_key'])
def test_startup_allows_gui_model_setup_but_execution_still_requires_it(tmp_path, mode):
    from memstara.operational import check
    values = configuration(tmp_path)
    values['OPENAI_API_KEY'] = 'YOUR_API_KEY' if mode == 'placeholder_key' else ''
    if mode == 'empty':
        from memstara.stage_models import AGENT_ROLES
        for role in ('LLM', *(role.upper() for role in AGENT_ROLES)):
            for field in ('PROVIDER', 'MODEL', 'API_BASE'):
                values[f'MEMSTARA_{role}_{field}'] = ''
    groups = derive(values, root=tmp_path)
    assert check(groups['control'], require_models=False)['configuration_valid']
    assert not check(groups['control'])['configuration_valid']
    broken = {**values, 'MEMSTARA_DATABASE_URL': 'invalid'}
    with pytest.raises(ValueError):
        derive(broken, root=tmp_path)


@pytest.mark.parametrize(
    "key,value",
    [
        ("MEMSTARA_DATABASE_URL", "postgresql://owner:password@remote.example/db"),
        ("MEMSTARA_VIEWER_DSN", "postgresql://boardowner:pass@localhost/boarddb"),
        ("CORE_VIEWER_DSN", "postgresql://reader:pass@localhost/wrongdb"),
        ("MOTORO_REDIS_URL", "redis://user:pass@localhost/0"),
        ("MEMSTARA_DATASET_PATH", "/private/data.csv"),
    ],
)
def test_invalid_settings_fail_without_credentials(tmp_path, key, value):
    values = configuration(tmp_path)
    values[key] = value
    with pytest.raises(ValueError) as error:
        derive(values, root=tmp_path)
    assert value not in str(error.value)


def test_custom_inputs_and_output_mapping(tmp_path):
    values = configuration(tmp_path)
    csv = tmp_path / "user-inputs/cohort.csv"
    csv.write_text("feature,target\n1,0\n")
    values["MEMSTARA_DATASET_PATH"] = str(csv)
    values["MEMSTARA_OUTPUT_DIR"] = "/host/research-output"
    groups = derive(values, root=tmp_path)
    assert groups["control"]["MEMSTARA_DATASET_PATH"] == str(csv)
    assert groups["control"]["MEMSTARA_OUTPUT_DIR"] == str(tmp_path / "outputs")


def test_example_has_unique_keys_and_covers_core_contract():
    import re

    text = (Path(__file__).resolve().parents[1] / ".env.example").read_text()
    keys = re.findall(r"^\s*(?:#\s*)?([A-Z][A-Z0-9_]*)=", text, re.M)
    assert len(keys) == len(set(keys))
    assert {"MEMSTARA_INPUTS_DIR", "MEMSTARA_QUESTION_MODEL"} <= set(keys)
    internal = {"MEMSTARA_VIEWER_DSN", "CORE_VIEWER_DSN", "COMPOSE_FILE", "COMPOSE_PROJECT_NAME"}
    assert not internal & set(keys)


def test_input_alias_matches_native_and_container_mount(tmp_path):
    values = configuration(tmp_path)
    host = tmp_path / "private-data"
    host.mkdir()
    (host / "study.csv").write_text("x,y\n1,0\n")
    (tmp_path / "user-inputs/study.csv").write_text("x,y\n1,0\n")
    file = tmp_path / ".env"
    file.write_text(
        file.read_text() + "MEMSTARA_INPUTS_DIR=private-data\nMEMSTARA_DATASET_PATH=user-inputs/study.csv\n"
    )
    values, _ = resolve({}, file=file)
    assert values["MEMSTARA_DATASET_PATH"] == str(host / "study.csv")
    mapped = derive(values, root=tmp_path)
    assert mapped["control"]["MEMSTARA_DATASET_PATH"] == str(tmp_path / "user-inputs/study.csv")


def test_conflicting_project_names_fail(tmp_path):
    configuration(tmp_path)
    file = tmp_path / ".env"
    file.write_text(file.read_text() + "COMPOSE_PROJECT_NAME=new\nMEMSTARA_COMPOSE_PROJECT=old\n")
    with pytest.raises(ValueError, match="conflicts"):
        resolve({}, file=file)


def test_inline_settings_cross_native_and_container_without_config_directory(tmp_path):
    configuration(tmp_path)
    file = tmp_path / '.env'
    with file.open('a') as stream:
        stream.write("MEMSTARA_PRICING_JSON='{\"profiles\":[]}'\n")
        stream.write("MEMSTARA_AZURE_PRICING_METERS_JSON='{\"profiles\":[]}'\n")
        stream.write("MEMSTARA_EXPLANATION_SOURCES_JSON='{}'\n")
    values, _ = resolve({}, file=file)
    groups = derive(values, root=tmp_path)
    assert not (tmp_path / 'config').exists()
    for key in ('MEMSTARA_PRICING_JSON', 'MEMSTARA_EXPLANATION_SOURCES_JSON',
                'MEMSTARA_AZURE_PRICING_METERS_JSON'):
        assert groups['control'][key] == values[key]
        assert key not in groups['api']


@pytest.mark.parametrize('setting', [
    "MEMSTARA_PRICING_JSON='private-invalid-json'",
    "MEMSTARA_PRICING_JSON='[]'",
    "MEMSTARA_PRICING_JSON='{}'",
    "MEMSTARA_EXPLANATION_SOURCES_JSON='private-invalid-json'",
    "MEMSTARA_PRICING_JSON='{\"profiles\":[]}'\nMEMSTARA_PRICING_PATH=missing.json",
])
def test_inline_configuration_errors_are_early_and_redacted(tmp_path, setting):
    configuration(tmp_path)
    file = tmp_path / '.env'
    with file.open('a') as stream:
        stream.write(setting + '\n')
    with pytest.raises(ValueError) as error:
        resolve({}, file=file)
    assert 'private-invalid-json' not in str(error.value)


def test_omitted_inputs_path_matches_compose_default(tmp_path):
    configuration(tmp_path)
    file = tmp_path / '.env'
    file.write_text(file.read_text().replace('MEMSTARA_INPUTS_DIR=user-inputs\n', ''))
    values, _ = resolve({}, file=file)
    assert values['MEMSTARA_INPUTS_DIR'] == str(tmp_path / 'user-inputs')
    assert derive(values, root=tmp_path)['control']['MEMSTARA_INPUTS_DIR'] == str(tmp_path / 'user-inputs')


def test_auto_viewers_are_private_and_reused_after_restart(tmp_path):
    from memstara.container_config import provision_viewers
    values = configuration(tmp_path)
    for key in ('MEMSTARA_VIEWER_DSN', 'CORE_VIEWER_DSN'):
        values.pop(key)
    first = provision_viewers(values, {})
    groups = derive(first, root=tmp_path)
    second = provision_viewers(values, groups['control'])
    for key in ('MEMSTARA_VIEWER_DSN', 'CORE_VIEWER_DSN'):
        assert first[key] == second[key]
        assert 'memstara_viewer:' in first[key]
    assert first['MEMSTARA_VIEWER_DSN'] != first['CORE_VIEWER_DSN']
    values['MEMSTARA_DATABASE_URL'] = values['MEMSTARA_DATABASE_URL'].replace('/boarddb', '/another')
    with pytest.raises(ValueError, match='explicit viewer credentials'):
        provision_viewers(values, groups['control'])


def test_explicit_viewers_are_not_overwritten(tmp_path):
    from memstara.container_config import provision_viewers
    values = configuration(tmp_path)
    assert provision_viewers(values, {}) == values


def test_reports_all_invalid_input_paths_without_disclosing_values(tmp_path):
    values = configuration(tmp_path)
    values['MEMSTARA_DATASET_PATH'] = '/private/sensitive-cohort.csv'
    values['AGENTIC_OKF_BUNDLE_DIR'] = str(tmp_path / 'user-inputs/missing-corpus')
    values['MEMSTARA_RESULTS_SKILL_PATH'] = '/private/sensitive-skill.md'
    with pytest.raises(ConfigurationError) as error:
        derive(values, root=tmp_path)
    message = str(error.value)
    assert all(key in message for key in ('MEMSTARA_DATASET_PATH', 'AGENTIC_OKF_BUNDLE_DIR',
                                         'MEMSTARA_RESULTS_SKILL_PATH'))
    assert 'sensitive' not in message
    assert 'missing-corpus' not in message


def test_docker_preflight_never_rewrites_persisted_service_settings(tmp_path, monkeypatch):
    import importlib.util
    import sys
    from pathlib import Path as RealPath
    entry = RealPath(__file__).resolve().parents[1] / 'deployment/configure.py'
    spec = importlib.util.spec_from_file_location('docker_configure_check', entry)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    values = configuration(tmp_path)
    persisted = tmp_path / 'generated/control/settings.json'
    persisted.parent.mkdir(parents=True)
    persisted.write_text('{"sentinel":"unchanged"}')
    monkeypatch.setattr(module, 'resolve', lambda *args, **kwargs: (values, {}))
    monkeypatch.setattr(module, 'Path', lambda value: tmp_path if str(value) == '/app'
                        else tmp_path / str(value).lstrip('/'))
    monkeypatch.setattr(sys, 'argv', ['configure.py', '--check'])
    for key in ('MEMSTARA_WEB_PORT', 'MEMSTARA_OUTPUT_DIR', 'HF_HOME', 'MEMSTARA_INPUTS_DIR', 'COMPOSE_PROJECT_NAME'):
        monkeypatch.delenv('COMPOSE_' + key, raising=False)
    assert module.main() == 0
    assert persisted.read_text() == '{"sentinel":"unchanged"}'
    assert not (tmp_path / 'generated/board').exists()
