from memstara.pipeline.report_evidence import evidence, instructions


def test_negative_permutation_scores_are_not_ranked_by_absolute_magnitude():
    row = {'task_id': 1, 'evaluation': {
        'feature_importance': {'anemia': .074, 'alcohol': .031, 'opioid': -.015,
                               'depression': -.032, 'illicit': -.035},
        'explanation': {'method': 'holdout_permutation_auc', 'shap': {'mean_absolute': {
            'anemia': .319, 'alcohol': .114, 'depression': .103, 'illicit': .084, 'opioid': .063}}},
        'question_contract': {'version': 'fixed_target_v1'}}}
    actual = evidence(row)
    assert [v['feature'] for v in actual['permutation_ranking']] == [
        'anemia', 'alcohol', 'opioid', 'depression', 'illicit']
    assert [v['feature'] for v in actual['shap_mean_absolute_ranking']] == [
        'anemia', 'alcohol', 'depression', 'illicit', 'opioid']
    assert actual['native_importance'].startswith('Not reported')
    assert [v['rank'] for v in actual['permutation_ranking']] == [1, 2, 3, 4, 5]
    assert 'rationale may state an expected association direction' in actual['directional_inference']
    assert 'AUTHORITATIVE MEASURED EVIDENCE' in instructions([row])


def test_missing_evidence_does_not_invent_importance_or_direction():
    assert instructions([{'task_id': 1}]) == ''
    actual = evidence({'evaluation': {'explanation': {}}})
    assert actual['permutation_ranking'] == actual['shap_mean_absolute_ranking'] == []
    assert 'native_importance' not in actual and 'directional_inference' not in actual
