"""Numerical contracts including undefined denominators and strict JSON storage."""
import json
import math
import pytest
from memstara.confusion_metrics import confusion_metrics
from memstara.metrics import binary_metrics


def test_known_confusion_counts_and_formulas():
    result = confusion_metrics(40, 10, 5, 45)
    m = result['metrics']
    assert result['matrix'] == [[40, 10], [5, 45]]
    assert m['accuracy'] == .85
    assert m['recall_sensitivity_tpr'] == .9
    assert m['specificity_tnr'] == .8
    assert m['precision_ppv'] == pytest.approx(45 / 55)
    assert m['f1'] == pytest.approx(90 / 105)
    assert m['positive_likelihood_ratio'] == 4.5
    assert m['negative_likelihood_ratio'] == pytest.approx(.125)
    assert m['diagnostic_odds_ratio'] == 36
    assert m['cohen_kappa'] == pytest.approx(.7)
    assert m['matthews_correlation_coefficient'] == pytest.approx(1750 / math.sqrt(55 * 50 * 50 * 45))
    assert set(m) == set(result['formulas'])
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize('counts', [(0, 0, 0, 0), (5, 0, 5, 0), (0, 5, 0, 5), (5, 0, 0, 5)])
def test_undefined_and_infinite_metrics_are_explicit(counts):
    result = confusion_metrics(*counts)
    assert {k for k, v in result['metrics'].items() if v is None} == set(result['unavailable'])
    json.dumps(result, allow_nan=False)


def test_no_positive_predictions_is_not_zero_precision():
    result = binary_metrics([0, 1, 0, 1], [.1, .2, .3, .4])
    assert result['precision_at_0_5'] is None
    assert result['f1_at_0_5'] == 0
    assert result['confusion_matrix']['counts'] == {'tn': 2, 'fp': 0, 'fn': 2, 'tp': 0}
    assert result['brier'] == pytest.approx((.01 + .64 + .09 + .36) / 4)


def test_pr_auc_is_distinct_from_average_precision():
    result = binary_metrics([0, 1, 1], [.8, .6, .2])
    assert result['pr_auc'] != result['average_precision']
    assert result['average_precision'] == pytest.approx((.5 + 2 / 3) / 2)


def test_confusion_metrics_match_independent_sklearn_implementations():
    from sklearn.metrics import (cohen_kappa_score, matthews_corrcoef, fbeta_score,
                                 balanced_accuracy_score, jaccard_score)
    actual = [0] * 50 + [1] * 50
    predicted = [0] * 40 + [1] * 10 + [0] * 5 + [1] * 45
    m = confusion_metrics(40, 10, 5, 45)['metrics']
    assert m['cohen_kappa'] == pytest.approx(cohen_kappa_score(actual, predicted))
    assert m['matthews_correlation_coefficient'] == pytest.approx(matthews_corrcoef(actual, predicted))
    assert m['balanced_accuracy'] == pytest.approx(balanced_accuracy_score(actual, predicted))
    assert m['jaccard_threat_score'] == pytest.approx(jaccard_score(actual, predicted))
    for beta, key in [(.5, 'f0_5'), (1, 'f1'), (2, 'f2')]:
        assert m[key] == pytest.approx(fbeta_score(actual, predicted, beta=beta))
