# This test imports local code from ../src/memstara/report_inputs.py.
# Cases include "projection preserves complete interpretation and excludes raw arrays" and "legacy
# fanout handoff uses every original without generated headings".
import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from memstara.report_inputs import execute, project


def row(trial=12):
    return {'trial': trial, 'result_id': 7, 'model': 'xgboost', 'auc': .7,
            'hypothesis': 'Question', 'interpretation': 'Measured association',
            'evaluation': {'auc': .7, 'predictions': [0] * 1000000}}


def test_projection_preserves_complete_interpretation_and_excludes_raw_arrays():
    original = row()
    original['interpretation'] = 'a' * 20000
    projected = project(original)
    assert projected['interpretation'] == original['interpretation']
    assert len(json.dumps(projected)) < 22000
    assert projected['scalar_evaluation']['auc'] == .7
    assert projected['evidence_scope']['omitted_text'] == []
    assert 'predictions' not in projected['scalar_evaluation']
    assert len(original['evaluation']['predictions']) == 1000000


def test_loop_is_scoped_and_raw_read_tools_are_not_available(tmp_path):
    invoke = AsyncMock(return_value=('Report', {'status': 'completed'}))
    read = AsyncMock(return_value={'results': [row()]})
    result = asyncio.run(execute({'run_tag': 'test'}, 13, tmp_path, ('agent', 'old'),
                                {'registry': None, 'tools': ['read_results']}, invoke, read))
    assert result[0] == 'Report'
    assert read.call_args.args[2] == {'run_tag': 'test', 'trial_start': 12, 'trial_end': 13}
    assert invoke.call_args.kwargs['tools'] == []
    assert len(invoke.call_args.args[1]) < 2000
    assert (tmp_path / 'report_io/loop-13.json').exists()


def test_out_of_scope_result_cannot_reach_model(tmp_path):
    invoke = AsyncMock()
    with pytest.raises(ValueError, match='outside'):
        asyncio.run(execute({'run_tag': 'test'}, 13, tmp_path, ('agent',),
                            {'registry': None}, invoke, AsyncMock(return_value={'results': [row(0)]})))
    invoke.assert_not_awaited()


def test_final_comparison_does_not_call_model(tmp_path):
    invoke = AsyncMock(return_value=('Saved explanation', {'status': 'completed'}))
    asyncio.run(execute({'run_tag': 'test'}, 13, tmp_path, ('agent',),
                        {'registry': None}, invoke, AsyncMock(return_value={'results': [row()]})))
    invoke.reset_mock()
    text, entry = asyncio.run(execute({'run_tag': 'test'}, None, tmp_path, ('agent',),
                                     {'registry': None}, invoke, AsyncMock(return_value={'results': [row()]})))
    invoke.assert_not_awaited()
    assert '| 12 | 7 | xgboost | 0.7 |' in text
    assert entry['status'] == 'completed'


@pytest.mark.parametrize('output', [None, {'output': 'Text', 'execution': {'status': 'failed'}},
                                   {'output': '', 'execution': {'status': 'completed'}}])
def test_final_comparison_cannot_hide_missing_or_failed_explanation(tmp_path, output):
    directory = tmp_path / 'report_io'
    directory.mkdir()
    if output is not None:
        (directory / 'loop-13-result-7-output.json').write_text(json.dumps(output))
    invoke = AsyncMock()
    text, entry = asyncio.run(execute({'run_tag': 'test'}, None, tmp_path, ('agent',),
                                     {'registry': None}, invoke, AsyncMock(return_value={'results': [row()]})))
    assert text == ''
    assert entry['status'] == 'failed'
    assert entry['missing_result_ids'] == [7]
    invoke.assert_not_awaited()


def test_legacy_fanout_handoff_uses_every_original_without_generated_headings(tmp_path):
    original = row()
    original['interpretation'] = '## Interpreter 1 — generated wrapper\nChanged aggregate'
    texts = ['  # shared-shap\n\n| Confidence | Robustness |\n|---|---|\n| yes | limited |\n', '```markdown\nOriginal LIME\n```\n']
    original['evaluation']['interpretations'] = [
        {'slot': slot, 'skill': skill, 'status': 'done', 'text': text, 'limitations': 'caveat'}
        for slot, skill, text in zip((1, 2), ('shared-shap', 'shared-lime'), texts)]
    output = '  # shared-hiv\n\nRetrieval evidence is cited as [database_id:document_id].\n'
    invoke = AsyncMock(return_value=(output, {'status': 'completed'}))
    text, _ = asyncio.run(execute({'run_tag': 'test'}, 13, tmp_path, ('agent',),
        {'registry': None}, invoke, AsyncMock(return_value={'results': [original]})))
    payload = json.loads(invoke.call_args.args[1])
    assert payload['interpretation'] == '\n\n'.join(texts)
    assert [item['text'] for item in payload['interpretations']] == texts
    assert payload['interpretations'][0]['limitations'] == 'caveat'
    assert text == output
    saved = json.loads((tmp_path / 'report_io/loop-13-result-7-output.json').read_text())
    assert saved['output'] == output
