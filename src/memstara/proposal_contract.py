# To trace how this module is used, follow its import in pipeline/proposal.py and
# experiment_registry.py.
"""Shared proposal stage identity, independent of execution orchestration."""

STAGES = ("question", "hypothesis", "data", "ml", "interpreter", "report")
