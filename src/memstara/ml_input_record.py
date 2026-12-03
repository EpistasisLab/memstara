# To trace how this module is used, follow its import in evaluation.py.
# For concrete inputs and expected outcomes, see ../../tests/test_ml_input_record.py.
"""Record fitted input names without reading patient values or changing fitting."""
def fitted_input_record(columns, fitted):
    record = {'version': 'ml_input_features_v1', 'raw_columns': [str(c) for c in columns],
              'raw_order_status': 'recorded', 'transformed_features': None,
              'transformed_status': 'not_recorded'}
    try:
        record['transformed_features'] = [str(c) for c in fitted.named_steps['encode'].get_feature_names_out()]
        record['transformed_status'] = 'recorded'
    except Exception as exc:
        record['transformed_error_type'] = type(exc).__name__
    return record
