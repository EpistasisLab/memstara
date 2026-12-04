# To trace how this module is used, follow its import in paired_ml.py and evaluation.py.
# For concrete inputs and expected outcomes, see ../../tests/test_typed_imputation.py and
# ../../tests/test_analysis_ready_policy.py.
"""Select numeric-only or typed-predictor preprocessing for the experiment."""

VERSION = "analysis_ready_v1"
TYPED = "typed_predictors_v1"


def resolve(snapshot=None):
    if snapshot is None:
        from memstara.evaluation import active_plan

        snapshot = active_plan()
    if not snapshot:
        return VERSION
    value = snapshot.get("preprocessing_policy", VERSION)
    if value not in (VERSION, TYPED):
        raise ValueError("Unsupported feature preprocessing policy")
    return value


def analysis_ready(snapshot=None):
    return resolve(snapshot) in (VERSION, TYPED)


def typed_predictors(snapshot=None):
    return resolve(snapshot) == TYPED


def requires_numeric(snapshot=None):
    return resolve(snapshot) == VERSION
