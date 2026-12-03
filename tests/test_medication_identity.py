# This test imports local code from ../src/memstara/matcher/catalog.py and
# ../src/memstara/matcher/matcher.py.
# Cases include "absent drug still returns semantic candidates" and "exact membership is reported
# separately from candidates".
# Some cases replace service.get_matcher with test doubles; follow those substitutions when
# interpreting the assertions.
# SOURCE: SANDBOX-ORIGINAL — verification around the unchanged ported matcher.
import json
from pathlib import Path
import runpy

import numpy as np
import pytest

from memstara.matcher.catalog import CatalogEntry
from memstara.matcher.matcher import Matcher
from memstara.matcher.service import VerifiedMatcher


def fixture_matcher(cls=VerifiedMatcher):
    names = ["NALOXONE", "VALACYCLOVIR", "BUPRENORPHINE", "METHADONE"]
    entries = [CatalogEntry(f"MED__{n}", "medication", n, "wide_passthrough", f"MED__{n}") for n in names]
    # Every drug gets identical similarity; ties use column names, not identity.
    return cls.build(entries, encoder=lambda texts: np.ones((len(texts), 2)))


@pytest.mark.parametrize("query", ["Naltrexone", "Varenicline", "Acamprosate"])
def test_absent_drug_still_returns_semantic_candidates(query):
    assert fixture_matcher(Matcher).match(query).matches
    result = fixture_matcher().match(query)
    assert len(result.matches) == 4
    assert result.note == ""


@pytest.mark.parametrize("query,column", [
    ("Buprenorphine", "MED__BUPRENORPHINE"), ("methadone", "MED__METHADONE"),
    ("MED__METHADONE", "MED__METHADONE"),
])
def test_exact_identity_has_no_special_rank_bonus(query, column):
    result = fixture_matcher().match(query, top_k=1)
    assert [m.feature_name for m in result.matches] == ["MED__BUPRENORPHINE"]


def test_both_mcp_surfaces_use_verified_matcher(monkeypatch):
    from memstara.matcher import service
    from memstara.mcp_servers import matcher as server
    monkeypatch.setattr(service, "get_matcher", fixture_matcher)
    single = json.loads(server.match_concept("Naltrexone", feature_type="medication"))
    batch = json.loads(server.match_concepts(["Naltrexone", "Methadone"]))["results"]
    assert single["candidates"] == batch[0]["candidates"] == batch[1]["candidates"]
    assert len(single["candidates"]) == 4


def test_diagnosis_ranking_is_unchanged():
    entry = CatalogEntry("DX__I10", "diagnosis", "hypertension", "wide_passthrough", "DX__I10")
    def encode(texts):
        return np.ones((len(texts), 2))
    result = VerifiedMatcher.build([entry], encoder=encode).match("hypertension")
    assert [m.feature_name for m in result.matches] == ["DX__I10"]
    assert result.matches[0].similarity == pytest.approx(1.)



@pytest.fixture
def medication_check():
    return runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/check_medication_identity.py"))


def test_original_five_queries_with_historical_positive_columns(medication_check):
    check_results, QUERIES = medication_check["check_results"], medication_check["QUERIES"]
    names = ["NALOXONE", "VALACYCLOVIR", "BUPRENORPHINE", "CITALOPRAM"]
    entries = [CatalogEntry(f"MED__{n}", "medication", n, "wide_passthrough", f"MED__{n}") for n in names]
    matcher = VerifiedMatcher.build(entries, encoder=lambda texts: np.ones((len(texts), 2)))
    rows = check_results(matcher, [e.feature_name for e in entries])
    assert [row["query"] for row in rows] == list(QUERIES)
    assert [row["present"] for row in rows] == [False, False, False, True, True]
    assert not any(row["historical_membership_changed"] for row in rows)


def test_replay_distinguishes_dataset_change_from_incorrect_match(medication_check):
    check_results = medication_check["check_results"]
    entry = CatalogEntry("MED__CITALOPRAM", "medication", "CITALOPRAM", "wide_passthrough", "MED__CITALOPRAM")
    matcher = VerifiedMatcher.build([entry], encoder=lambda texts: np.ones((len(texts), 2)))
    rows = check_results(matcher, [entry.feature_name])
    assert [r["query"] for r in rows if r["historical_membership_changed"]] == ["Buprenorphine"]
    with pytest.raises(AssertionError, match="catalog and dataset header disagree"):
        check_results(matcher, [entry.feature_name, "MED__BUPRENORPHINE"])


def test_exact_membership_is_reported_separately_from_candidates(medication_check):
    check_results = medication_check["check_results"]
    names = ["NALOXONE", "CITALOPRAM"]
    entries = [CatalogEntry(f"MED__{n}", "medication", n, "wide_passthrough", f"MED__{n}") for n in names]
    matcher = VerifiedMatcher.build(entries, encoder=lambda texts: np.ones((len(texts), 2)))
    rows = check_results(matcher, [e.feature_name for e in entries],
                         ("Buprenorphine", "Naltrexone", "Naloxone", "Citalopram"))
    assert [r["present"] for r in rows] == [False, False, True, True]
    assert not rows[2]["historical_membership_changed"]
