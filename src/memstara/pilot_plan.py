"""Prepare an ASAREE experiment draft without network access or model calls.

python -m memstara.pilot_plan --output outputs/experiments/pilot.json
Model IDs, budget, dataset review and provider binding are required before execution.
"""
import argparse
import json
import math
from pathlib import Path


def build_plan(qwen=None, sonnet=None, max_cost_usd=None):
    if max_cost_usd is not None and (not math.isfinite(max_cost_usd) or max_cost_usd <= 0):
        raise ValueError('Budget must be finite and positive')
    models = [qwen or 'QWEN_MODEL_REQUIRED', sonnet or 'SONNET_MODEL_REQUIRED']
    if len(set(models)) != 2:
        raise ValueError('Use distinct Qwen and Sonnet model IDs')
    metrics = [{'id': key, 'name': name, 'direction': direction, 'primary': key == 'auc'}
               for key, name, direction in [('auc', 'AUROC', 'maximize'), ('pr_auc', 'PR-AUC', 'maximize'),
                   ('average_precision', 'Average precision', 'maximize'), ('brier', 'Brier', 'minimize'),
                   ('f1_at_0_5', 'F1 at 0.5', 'maximize')]]
    factors = [{'name': 'llm_model', 'levels': models, 'level_labels': ['Qwen', 'Sonnet']}]
    return {
        'version': 'memstara_asaree_pilot_v1.1', 'status': 'draft_not_executed',
        'owner_application': 'ASAREE', 'max_cost_usd': max_cost_usd,
        'execution_blockers': [name for missing, name in [
            (not qwen, 'Exact Qwen model/deployment ID'), (not sonnet, 'Exact Sonnet model/deployment ID'),
            (max_cost_usd is None, 'Approved total cost ceiling'),
            (True, 'Review cohort, target timing, leakage and freeze study inputs'),
            (True, 'Bind ASAREE protocol, model providers and measured metric producer')]
            if missing],
        'create_request': {'name': 'Memstara model pilot', 'design_type': 'factorial', 'factors': factors,
            'task_brief': {'purpose': 'Descriptive full-pipeline pilot; not a controlled downstream skill comparison',
                           'data_policy': 'Keep cohort rows local; export measurements and provenance only'}},
        # ASAREE custom producer outputs are opaque; do not misdeclare them as runtime metrics.
        'analysis_metrics': metrics,
        'design_patch': {'design_spec': {'factors': factors, 'replicates': 10, 'metrics': [
            {**metric, 'kind': 'custom', 'valueType': 'opaque', 'direction': 'neutral',
             'primary': False, 'aggregation': 'none'} for metric in metrics]}},
        'schedule': [{'attempt_id': f'pilot-v1-1-{label}{rep:02d}', 'block': rep,
                      'model': model, 'replicate': rep, 'pipeline_replicates': 1}
                     for rep in range(1, 11)
                     for label, model in (list(zip(('Q', 'S'), models, strict=True)) if rep % 2
                                          else list(zip(('Q', 'S'), models, strict=True))[::-1])],
        'fixed_settings': {'hypothesis_skill': 'addiction-sdoh', 'pipeline_replicates': 1,
                           'prior_ml_feedback': False, 'trials': 1, 'hypothesis_agents': 1, 'interpret_agents': 1,
                           'evaluation': {'engine': 'xgboost', 'seed': 42, 'test_size': .25,
                                          'folds': 0, 'replicates': 1, 'search_trials': 1},
                           'interpretation_skill': 'interpreter_factual_observations',
                           'explanation_skill': 'report_clinical_explanations'},
        'required_artifacts': ['frozen prompts and hashes', 'dataset hash and split IDs',
                               'all measured metrics and confusion matrices', 'report quality reviews',
                               'failed attempts', 'tokens, cost, latency and provider/model IDs'],
        'comparison_boundary': 'Generated hypotheses may differ; do not attribute performance differences to '
                               'downstream agent combinations. Controlled configuration experiments in ASAREE '
                               'must freeze the same hypothesis, predictors, data, splits and evaluator.',
        'random_control': {'required': False, 'scope': 'Separate follow-up experiment'},
        'promotion_gate': 'No automatic configuration promotion to Memstara; require reviewed paired results, '
                          'failure rates, costs and a separately frozen validation protocol.',
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qwen-model')
    parser.add_argument('--sonnet-model')
    parser.add_argument('--max-cost-usd', type=float)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    plan = build_plan(args.qwen_model, args.sonnet_model, args.max_cost_usd)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(plan, stream, indent=2, allow_nan=False)
    print(f'Draft written: {args.output}; 20 planned attempts; no execution started.')


if __name__ == '__main__':
    main()
