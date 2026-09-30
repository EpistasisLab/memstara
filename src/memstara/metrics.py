"""Binary held-out metrics with explicit definitions and finite JSON values."""


def binary_metrics(labels, probability):
    import numpy as np
    from sklearn.metrics import (accuracy_score, auc, average_precision_score,
                                 confusion_matrix, f1_score, precision_recall_curve, roc_auc_score)
    labels, probability = np.asarray(labels), np.asarray(probability)
    if labels.ndim != 1 or probability.shape != labels.shape or not len(labels):
        raise ValueError("Expected equal nonempty vectors")
    if not np.isin(labels, [0, 1]).all() or not np.isfinite(probability).all():
        raise ValueError("Expected binary labels and finite probabilities")
    if ((probability < 0) | (probability > 1)).any():
        raise ValueError("Probabilities must be in [0, 1]")
    predicted = probability >= .5
    tn, fp, fn, tp = confusion_matrix(labels, predicted, labels=[0, 1]).ravel()
    from memstara.confusion_metrics import confusion_metrics
    confusion = confusion_metrics(int(tn), int(fp), int(fn), int(tp))
    precision, recall, _ = precision_recall_curve(labels, probability)
    return {
        'confusion_matrix': confusion,
        'auc': float(roc_auc_score(labels, probability)) if len(np.unique(labels)) == 2 else None,
        'pr_auc': float(auc(recall, precision)) if (labels == 1).any() else None,
        'average_precision': float(average_precision_score(labels, probability)) if (labels == 1).any() else None,
        'brier': float(np.mean((probability - labels) ** 2)),
        'f1_at_0_5': float(f1_score(labels, predicted, zero_division=0)) if 2 * tp + fp + fn else None,
        'accuracy_at_0_5': float(accuracy_score(labels, predicted)),
        'balanced_accuracy_at_0_5': confusion['metrics']['balanced_accuracy'],
        'precision_at_0_5': float(tp / (tp + fp)) if tp + fp else None,
        'recall_at_0_5': float(tp / (tp + fn)) if tp + fn else None,
        'specificity_at_0_5': float(tn / (tn + fp)) if tn + fp else None,
    }


METRIC_DEFINITIONS = {
    'auc': 'ROC AUC; higher is better',
    'pr_auc': 'Trapezoidal area under the precision-recall curve; higher is better',
    'average_precision': 'Non-interpolated average precision; distinct from trapezoidal PR-AUC',
    'brier': 'Mean squared positive-class probability error, binary scale [0, 1]; lower is better',
    'threshold': '0.5 fixed before evaluation; not selected on the test set',
    'missing': 'Null means undefined, not zero; inspect class counts and operating-point counts',
    'variability': 'Population standard deviation across recorded splits; not a confidence interval',
}


def summarize_metrics(runs):
    import numpy as np
    keys = ('auc', 'pr_auc', 'average_precision', 'brier', 'f1_at_0_5', 'accuracy_at_0_5',
            'balanced_accuracy_at_0_5', 'precision_at_0_5', 'recall_at_0_5', 'specificity_at_0_5')
    summaries = {}
    for key in keys:
        values = [r[key] for r in runs if r.get(key) is not None]
        summaries[key] = {'mean': float(np.mean(values)) if values else None,
                          'std': float(np.std(values)) if values else None, 'n': len(values)}
    return summaries
