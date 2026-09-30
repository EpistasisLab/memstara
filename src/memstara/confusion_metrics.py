"""Binary confusion-matrix counts, formulas and explicit undefined-value reasons."""
import math


def confusion_metrics(tn, fp, fn, tp):
    counts = {'tn': tn, 'fp': fp, 'fn': fn, 'tp': tp}
    if any(type(v) is not int or v < 0 for v in counts.values()):
        raise ValueError('Confusion counts must be nonnegative integers')
    n = tn + fp + fn + tp
    positive, negative = tp + fn, tn + fp
    predicted_positive, predicted_negative = tp + fp, tn + fn
    values, formulas, unavailable = {}, {}, {}

    def ratio(name, numerator, denominator, formula, *, infinite=False):
        formulas[name] = formula
        if denominator == 0:
            values[name] = None
            unavailable[name] = ('positive_infinity: positive numerator / zero denominator'
                                 if infinite and numerator > 0 else 'undefined: zero denominator')
        else:
            values[name] = numerator / denominator
        return values[name]

    accuracy = ratio('accuracy', tp + tn, n, '(TP+TN)/N')
    ratio('error_rate', fp + fn, n, '(FP+FN)/N')
    recall = ratio('recall_sensitivity_tpr', tp, positive, 'TP/(TP+FN)')
    specificity = ratio('specificity_tnr', tn, negative, 'TN/(TN+FP)')
    precision = ratio('precision_ppv', tp, predicted_positive, 'TP/(TP+FP)')
    npv = ratio('negative_predictive_value', tn, predicted_negative, 'TN/(TN+FN)')
    ratio('false_positive_rate', fp, negative, 'FP/(TN+FP)')
    ratio('false_negative_rate', fn, positive, 'FN/(TP+FN)')
    ratio('false_discovery_rate', fp, predicted_positive, 'FP/(TP+FP)')
    ratio('false_omission_rate', fn, predicted_negative, 'FN/(TN+FN)')
    ratio('prevalence', positive, n, '(TP+FN)/N')
    ratio('negative_prevalence', negative, n, '(TN+FP)/N')
    ratio('predicted_positive_rate', predicted_positive, n, '(TP+FP)/N')
    ratio('predicted_negative_rate', predicted_negative, n, '(TN+FN)/N')
    for beta, key in [(.5, 'f0_5'), (1, 'f1'), (2, 'f2')]:
        b = beta ** 2
        ratio(key, (1 + b) * tp, (1 + b) * tp + b * fn + fp,
              f'(1+{b})*TP/((1+{b})*TP+{b}*FN+FP)')
    ratio('jaccard_threat_score', tp, tp + fp + fn, 'TP/(TP+FP+FN)')
    ratio('negative_class_f1', 2 * tn, 2 * tn + fp + fn, '2*TN/(2*TN+FP+FN)')
    ratio('matthews_correlation_coefficient', tp * tn - fp * fn,
          math.sqrt(predicted_positive * positive * negative * predicted_negative),
          '(TP*TN-FP*FN)/sqrt((TP+FP)*(TP+FN)*(TN+FP)*(TN+FN))')
    agreement = ratio('expected_agreement', positive * predicted_positive + negative * predicted_negative,
                      n * n, '((TP+FN)*(TP+FP)+(TN+FP)*(TN+FN))/N^2')
    ratio('cohen_kappa', n * (tp + tn) - positive * predicted_positive - negative * predicted_negative,
          n * n - positive * predicted_positive - negative * predicted_negative,
          '(accuracy-expected_agreement)/(1-expected_agreement)')
    ratio('positive_likelihood_ratio', tp * negative, fp * positive, 'TPR/FPR', infinite=True)
    ratio('negative_likelihood_ratio', fn * negative, tn * positive, 'FNR/TNR', infinite=True)
    ratio('diagnostic_odds_ratio', tp * tn, fp * fn, '(TP*TN)/(FP*FN)', infinite=True)

    def derived(name, dependencies, compute, formula):
        formulas[name] = formula
        if any(v is None for v in dependencies):
            values[name] = None
            unavailable[name] = 'undefined: a component metric is undefined'
        else:
            values[name] = compute()

    derived('balanced_accuracy', [recall, specificity], lambda: (recall + specificity) / 2, '(TPR+TNR)/2')
    derived('balanced_error_rate', [recall, specificity], lambda: 1 - (recall + specificity) / 2, '1-balanced_accuracy')
    derived('youden_j_informedness', [recall, specificity], lambda: recall + specificity - 1, 'TPR+TNR-1')
    derived('markedness', [precision, npv], lambda: precision + npv - 1, 'PPV+NPV-1')
    derived('fowlkes_mallows', [precision, recall], lambda: math.sqrt(precision * recall), 'sqrt(PPV*TPR)')
    derived('geometric_mean_sensitivity_specificity', [recall, specificity],
            lambda: math.sqrt(recall * specificity), 'sqrt(TPR*TNR)')
    derived('macro_f1', [values['f1'], values['negative_class_f1']],
            lambda: (values['f1'] + values['negative_class_f1']) / 2, '(F1_positive+F1_negative)/2')
    derived('weighted_f1', [values['f1'], values['negative_class_f1'], accuracy],
            lambda: (positive * values['f1'] + negative * values['negative_class_f1']) / n,
            '(positive_support*F1_positive+negative_support*F1_negative)/N')
    derived('micro_f1', [accuracy], lambda: accuracy, 'accuracy for single-label binary classification')
    assert agreement is None or 0 <= agreement <= 1
    return {'labels': [0, 1], 'rows': 'actual', 'columns': 'predicted', 'matrix': [[tn, fp], [fn, tp]],
            'counts': counts, 'n': n, 'actual_positive': positive, 'actual_negative': negative,
            'predicted_positive': predicted_positive, 'predicted_negative': predicted_negative,
            'probability_cutoff': .5, 'positive_class': 1, 'metrics': values,
            'formulas': formulas, 'unavailable': unavailable}
