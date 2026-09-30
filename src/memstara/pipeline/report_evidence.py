"""Measured method and rankings; never infer feature directions from global SHAP."""
import json
import math


def ranked(values):
    entries = [(name, value) for name, value in (values or {}).items()
               if isinstance(value, (int, float)) and not isinstance(value, bool)
               and math.isfinite(value)]
    return [{'rank': index, 'feature': name, 'score': value} for index, (name, value) in
            enumerate(sorted(entries, key=lambda item: (-item[1], item[0])), 1)]


def evidence(row):
    measured = row.get('evaluation') or {}
    if isinstance(measured, str):
        measured = json.loads(measured)
    explanation = measured.get('explanation') or {}
    permutation = explanation.get('method') == 'holdout_permutation_auc'
    shap = explanation.get('shap') or {}
    result = {
        'task_id': row.get('task_id'),
        'importance_method': explanation.get('method', 'not reported'),
        'permutation_ranking': ranked(measured.get('feature_importance')) if permutation else [],
        'shap_mean_absolute_ranking': ranked(shap.get('mean_absolute')),
        'ranking_rule': 'Descending recorded score; equal-score features are alphabetized for display only.',
        'direction_rule': 'Global mean signed SHAP is not a feature-presence effect or an association direction.',
    }
    if permutation:
        result['native_importance'] = 'Not reported. These scores are held-out permutation AUC decreases.'
    contract = measured.get('question_contract') or {}
    if contract.get('version') == 'fixed_target_v1':
        result['directional_inference'] = (
            'The rationale may state an expected association direction. Neither negative permutation '
            'importance nor global signed SHAP tests that direction. Do not claim reversal from them; '
            'distinguish expected direction from measured feature-conditioned effects.')
    return result


def instructions(rows):
    facts = [evidence(row) for row in rows if row.get('evaluation')]
    if not facts:
        return ''
    return ('\nAUTHORITATIVE MEASURED EVIDENCE (computed by code, overrides conflicting upstream prose):\n'
            + json.dumps(facts, ensure_ascii=False)
            + '\nCopy these ordered rankings exactly, including the explicit rank numbers. '
            'Use separate Permutation Rank and SHAP Rank columns when combining them in one table. '
            'Correct conflicting upstream statements in all sections, including the opening and conclusion. '
            'Do not assert a reversed hypothesis direction from negative importance or signed SHAP.\n')
