# This test imports local code from ../src/memstara/ml_input_record.py.
# Cases include "records fitted encoder order and missing metadata".
from types import SimpleNamespace
from memstara.ml_input_record import fitted_input_record


def test_records_fitted_encoder_order_and_missing_metadata():
    encoder = SimpleNamespace(get_feature_names_out=lambda: ['numeric_b','category_a_yes'])
    record = fitted_input_record(['b','a'], SimpleNamespace(named_steps={'encode':encoder}))
    assert record['raw_columns'] == ['b','a']
    assert record['transformed_features'] == ['numeric_b','category_a_yes']
    assert record['transformed_status'] == 'recorded'
    missing = fitted_input_record(['a'], SimpleNamespace(named_steps={}))
    assert missing['transformed_features'] is None
    assert missing['transformed_error_type'] == 'KeyError'
