# This test imports local code from ../src/memstara/matcher/catalog.py and
# ../src/memstara/matcher/service.py.
# Cases include "codes types medication and family do not override cosine" and "both tool surfaces
# ignore legacy filters".
# Some cases replace service.get_matcher with test doubles; follow those substitutions when
# interpreting the assertions.
"""Operational retrieval uses only cosine ranks, with no semantic floor."""
import json

import numpy as np
import pytest

from memstara.matcher.catalog import CatalogEntry
from memstara.matcher.service import VerifiedMatcher


def matcher():
    entries = [
        CatalogEntry('DX__I10', 'diagnosis', 'I10', 'wide_passthrough', 'DX__I10'),
        CatalogEntry('MED__EXAMPLE', 'medication', 'drug', 'wide_passthrough', 'MED__EXAMPLE'),
        CatalogEntry('CAT__A', 'demographic', 'a', 'categorical', 'family'),
        CatalogEntry('CAT__B', 'demographic', 'b', 'categorical', 'family'),
    ]
    return VerifiedMatcher(entries, np.array([[-1., 0.], [.6, .8], [1., 0.], [0., 1.]]),
                           encoder=lambda texts: np.array([[1., 0.]] * len(texts)))


def test_codes_types_medication_and_family_do_not_override_cosine():
    m = matcher()
    for query in ('I10', 'MED__EXAMPLE', 'unknown code Z99', 'family'):
        result = m.match(query, feature_type='diagnosis', threshold=.99, top_k=2)
        assert [r.feature_name for r in result.matches] == ['CAT__A', 'MED__EXAMPLE']
        assert [r.similarity for r in result.matches] == pytest.approx([1., .6])


def test_lower_ranked_alternatives_include_negative_similarity():
    m = matcher()
    small = m.match('concept', top_k=2)
    expanded = m.match('concept', threshold=1., top_k=10)
    assert expanded.matches[:2] == small.matches
    assert [r.similarity for r in expanded.matches] == pytest.approx([1., .6, 0., -1.])


def test_both_tool_surfaces_ignore_legacy_filters(monkeypatch):
    from memstara.matcher import service
    from memstara.mcp_servers import matcher as server
    monkeypatch.setattr(service, 'get_matcher', matcher)
    single = json.loads(server.match_concept('I10', feature_type='lab', threshold=1., top_k=4))
    batch = json.loads(server.match_concepts(['I10'], top_k=4))['results'][0]
    assert single == batch
    assert len(single['candidates']) == 4
