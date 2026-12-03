# To trace how this module is used, follow its import in export_files.py.
"""Describe saved ML inputs; never infer model columns from proposed hypotheses."""
HEADERS = ['result_uid', 'Run Tag', 'Result ID', 'Analysis Task ID', 'Pipeline Number',
           'Pipeline Replicate', 'Model Fit within Result', 'Model', 'Input Stage',
           'Input Position', 'CSV Column', 'Model Input Feature', 'Evidence Status', 'Evidence Source']


def input_rows(results):
    for result in results:
        measured = result.get('evaluation') or {}
        fits = (measured.get('evaluation') or {}).get('replicates') or [None]
        for index, fit in enumerate(fits):
            fit = fit or {}
            record = fit.get('ml_input') or {}
            prefix = [result.get(k) for k in ('result_uid', 'run_tag', 'result_id', 'task_id',
                                             'pipeline_number', 'replicate_number')]
            prefix += [index + 1 if fits != [None] else None, measured.get('model') or result.get('model')]
            raw = record.get('raw_columns')
            source = 'evaluation.evaluation.replicates[].ml_input.raw_columns'
            if not isinstance(raw, list):
                raw = measured.get('features')
                source = 'evaluation.features (recorded ML input columns)'
            if isinstance(raw, list) and raw:
                for position, column in enumerate(raw, 1):
                    yield prefix + ['raw', position, column, None, 'recorded', source]
            else:
                # Data-stage subset columns do not prove what the estimator consumed.
                yield prefix + ['raw', None, None, None, 'Not recorded', None]
            encoded = record.get('transformed_features')
            if isinstance(encoded, list) and encoded:
                for position, feature in enumerate(encoded, 1):
                    yield prefix + ['transformed', position, None, feature, 'recorded',
                                    'evaluation.evaluation.replicates[].ml_input.transformed_features']
            else:
                yield prefix + ['transformed', None, None, None, 'Not recorded', None]
