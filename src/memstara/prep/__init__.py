# Start with sample.py when exercising the pipeline with a synthetic cohort and matching knowledge
# source.
"""Making the data a run reads.

    sample.py  a synthetic cohort and a matching OKF bundle — no real data needed
    hiv.py     the HIV suppression cohort, built from the shared de-identified export
    nhanes.py  an NHANES-derived cohort

Each is run once, by hand, before a pipeline:

    python -m memstara.prep.sample
"""
