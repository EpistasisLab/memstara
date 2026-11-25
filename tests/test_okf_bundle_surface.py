"""Exercise the real OKF reader with a synthetic nested bundle, no cohort data."""
import json

import pytest

pytest.importorskip("motoro.mcp_servers.okf")
from memstara.mcp_servers import okf


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    for relative, branch in [("alpha/deep/one.md", "a"), ("beta/two.md", "b")]:
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"---\ntitle: Synthetic finding\nbranch: {branch}\n---\n## Evidence\nSynthetic only.\n")
    monkeypatch.setattr(okf, "_bundle_root", lambda: tmp_path)
    monkeypatch.delenv("MEMSTARA_OKF_FIELDS", raising=False)
    return tmp_path


def test_nested_bundle_loads_and_is_addressable(bundle):
    result = json.loads(okf.okf_list_domains())
    assert result["total"] == 2
    assert {d["slug"]: d["documents"] for d in result["domains"]} == {"alpha": 1, "beta": 1}
    result = json.loads(okf.okf_read("alpha/deep/one"))
    assert "Synthetic only." in json.dumps(result)
    assert '"error"' not in json.dumps(result)


def test_nested_evidence_edits_invalidate_cache(bundle):
    assert "Synthetic only." in okf._read_documents("alpha/deep/one")
    path = bundle / "alpha/deep/one.md"
    path.write_text("---\ntitle: Updated nested evidence\n---\nNew evidence text.\n")
    assert "New evidence text." in okf._read_documents("alpha/deep/one")


def test_domains_respect_same_lock_as_reader(bundle, monkeypatch):
    monkeypatch.setenv("MEMSTARA_OKF_FIELDS", "branch=a")
    result = json.loads(okf.okf_list_domains())
    assert result["total"] == 1
    assert [d["slug"] for d in result["domains"]] == ["alpha"]
    assert "outside" in okf.okf_read("beta/two")


def test_invalid_lock_is_an_error_not_an_unconfined_count(bundle, monkeypatch):
    monkeypatch.setenv("MEMSTARA_OKF_FIELDS", "invalid")
    assert "error" in json.loads(okf.okf_list_domains())


@pytest.mark.parametrize('lock', ['', 'branch=a', 'branch=b', 'branch=absent'])
def test_reader_resolves_duplicate_names_within_locked_branch(bundle, monkeypatch, lock):
    (bundle / 'beta/one.md').write_text(
        '---\ntitle: Other finding\nbranch: b\n---\nOther evidence.\n')
    if lock:
        monkeypatch.setenv('MEMSTARA_OKF_FIELDS', lock)
    row = json.loads(okf._read_documents('one'))['documents'][0]
    if not lock:
        assert row['error'] == 'ambiguous'
        assert set(row['candidates']) == {'alpha/deep/one', 'beta/one'}
    elif lock == 'branch=absent':
        assert 'outside' in row['error']
        assert 'candidates' not in row
    else:
        assert 'error' not in row
        assert row['id'] == ('alpha/deep/one' if lock == 'branch=a' else 'beta/one')


def test_reader_ambiguity_lists_only_accessible_candidates(bundle, monkeypatch):
    for relative, branch in [('alpha/one.md', 'a'), ('beta/one.md', 'b')]:
        (bundle / relative).write_text(
            f'---\ntitle: Duplicate\nbranch: {branch}\n---\nSynthetic.\n')
    monkeypatch.setenv('MEMSTARA_OKF_FIELDS', 'branch=a')
    row = json.loads(okf._read_documents('one'))['documents'][0]
    assert row['error'] == 'ambiguous'
    assert set(row['candidates']) == {'alpha/one', 'alpha/deep/one'}


def test_search_domain_suggestions_remain_inside_locked_branch(bundle, monkeypatch):
    monkeypatch.setenv('MEMSTARA_OKF_FIELDS', 'branch=a')
    result = json.loads(okf.okf_search('synthetic', domain='missing-domain'))
    assert result['domains'] == ['alpha']


def test_invalid_lock_is_checked_before_domain_suggestions(bundle, monkeypatch):
    monkeypatch.setenv('MEMSTARA_OKF_FIELDS', 'invalid')
    result = json.loads(okf.okf_search('synthetic', domain='missing-domain'))
    assert 'not a filter' in result['error']
    assert 'domains' not in result


def test_empty_search_filter_suggestions_remain_inside_locked_branch(bundle, monkeypatch):
    monkeypatch.setenv('MEMSTARA_OKF_FIELDS', 'branch=a')
    result = json.loads(okf.okf_search('synthetic', tags='absent-tag'))
    assert result['values']['branch'] == ['a']


def test_failed_read_is_saved_outside_trace_files(bundle, monkeypatch):
    config = bundle / "run-config.json"
    config.write_text("{}")
    monkeypatch.setenv("MEMSTARA_RUN_CONFIG", str(config))
    response = okf.okf_read("alpha/deep/one,absent-document")
    assert "no document answers" in response
    event = json.loads((bundle / "knowledge_reads.jsonl").read_text())
    assert [row["status"] for row in event["results"]] == ["read", "failed"]
    assert event["results"][1]["ref"] == "absent-document"
    assert "Synthetic only." not in json.dumps(event)


def test_audit_failure_is_not_silently_hidden(bundle, monkeypatch):
    monkeypatch.setenv("MEMSTARA_RUN_CONFIG", str(bundle / "missing-directory" / "config.json"))
    assert "audit_error" in json.loads(okf.okf_read("alpha/deep/one"))


def test_auto_section_reads_kg_instances_instead_of_nonexistent_bottom_line(bundle):
    path = bundle / 'alpha' / 'kg.md'
    path.write_text('---\ntitle: KG example\n---\n# Metapath\nSYMPTOMMANIFESTATIONOFDISEASE\n'
                    '# Evidence — OBSERVED\nObserved support.\n# Instances\nDelirium → clinical entity\n')
    result = json.loads(okf._read_documents('kg', section='auto'))
    row = result['documents'][0] if 'documents' in result else result['results'][0]
    assert row['section'] == 'Instances'
    assert 'Delirium' in row['text']
    assert 'SYMPTOMMANIFESTATIONOFDISEASE' not in row['text']
    assert 'Evidence — OBSERVED' in row['sections']


def test_auto_section_preserves_literature_and_whole_body_fallback(bundle):
    (bundle / 'alpha' / 'paper.md').write_text('---\ntitle: Paper\n---\n# Bottom line\nConclusion.\n')
    assert 'Conclusion.' in okf._read_documents('paper', section='auto')
    assert 'Synthetic only.' in okf._read_documents('alpha/deep/one', section='auto')


@pytest.fixture
def classified_bundle(bundle):
    (bundle / 'alpha/deep/one.md').write_text(
        '---\ntitle: HIV synthetic finding\nterminus_kind: psychiatric\n'
        'mechanism_family: comorbidity\n---\nSynthetic.\n')
    (bundle / 'beta/two.md').write_text(
        '---\ntitle: HIV synthetic finding\nterminus_kind: sud\nmechanism_family: toxicity\n---\nSynthetic.\n')
    return bundle


def test_invalid_filter_never_reaches_scoring(classified_bundle, monkeypatch):
    def forbidden(_):
        pytest.fail('Invalid filters must be rejected before search scoring')
    monkeypatch.setattr(okf, '_idf', forbidden)
    for kwargs in ({'fields': 'terminus_kind=hiv'}, {'filters': {'terminus_kind': 'hiv'}}):
        result = json.loads(okf.okf_search('HIV', **kwargs))
        assert result['code'] == 'invalid_filter'
        assert result['searched'] == 0
        assert result['values']['terminus_kind'] == ['psychiatric', 'sud']
        assert result['requested_filters'] == {'terminus_kind': 'hiv'}


def test_topic_search_correction_and_legacy_equivalence(classified_bundle):
    assert json.loads(okf.okf_search('HIV'))['searched'] == 2
    selected = json.loads(okf.okf_search('HIV', filters={'terminus_kind': 'sud'}))
    assert selected == json.loads(okf.okf_search('HIV', fields='terminus_kind=sud'))
    assert selected['searched'] == 1
    assert selected['applied_filters'] == {'terminus_kind': 'sud'}
    assert 'error' in json.loads(okf.okf_search('HIV', fields='terminus_kind=sud',
                                              filters={'terminus_kind': 'psychiatric'}))


def test_choices_and_search_respect_lock(classified_bundle, monkeypatch):
    monkeypatch.setenv('MEMSTARA_OKF_FIELDS', 'terminus_kind=sud')
    choices = json.loads(okf.okf_list_domains())['filter_options']
    assert choices == {'terminus_kind': ['sud'], 'mechanism_family': ['toxicity']}
    assert 'error' in json.loads(okf.okf_search('HIV', filters={'terminus_kind': 'psychiatric'}))
    assert json.loads(okf.okf_search('HIV'))['searched'] == 1
    result = json.loads(okf.okf_search('HIV', filters={'mechanism_family': 'comorbidity'}))
    assert result['code'] == 'invalid_filter'
    assert result['values'] == {'mechanism_family': ['toxicity']}


def test_valid_values_with_empty_intersection_do_not_broaden(classified_bundle):
    result = json.loads(okf.okf_search('HIV', filters={
        'terminus_kind': 'sud', 'mechanism_family': 'comorbidity'}))
    assert 'error' in result
    assert 'results' not in result


def test_model_schema_uses_bundle_choices_and_rejects_invention(classified_bundle):
    import asyncio
    from mcp.server.fastmcp.exceptions import ToolError

    okf.register_search_schema()

    async def check():
        tool = next(t for t in await okf.mcp.list_tools() if t.name == 'okf_search')
        schema = tool.inputSchema
        assert schema['properties']['fields']['const'] == ''
        assert 'filters' in schema['properties']
        encoded = json.dumps(schema)
        assert 'psychiatric' in encoded and 'sud' in encoded
        assert '"hiv"' not in encoded
        with pytest.raises(ToolError):
            await okf.mcp.call_tool('okf_search', {'queries': 'HIV', 'filters': {'terminus_kind': 'hiv'}})
        with pytest.raises(ToolError):
            await okf.mcp.call_tool('okf_search', {'queries': 'HIV', 'filters': {'unknown': 'sud'}})
        with pytest.raises(ToolError):
            await okf.mcp.call_tool('okf_search', {'queries': 'HIV', 'fields': 'terminus_kind=hiv'})
        response = await okf.mcp.call_tool('okf_search', {'queries': 'HIV', 'filters': {'terminus_kind': 'sud'}})
        assert 'applied_filters' in str(response)
    asyncio.run(check())


def test_schema_without_classifications_allows_unfiltered_search(bundle):
    import asyncio
    okf.register_search_schema()
    async def check():
        result = await okf.mcp.call_tool('okf_search', {'queries': 'Synthetic'})
        assert 'searched' in str(result)
    asyncio.run(check())


def test_source_first_browse_is_paged_and_has_no_concept_query(bundle, monkeypatch):
    from memstara.pipeline.okf_concept_origin import VERSION, validate
    config=bundle/'config.json'
    plan={'run_tag':'run','question_concept_origin_policy':VERSION}
    config.write_text(json.dumps(plan));monkeypatch.setenv('MEMSTARA_RUN_CONFIG',str(config))
    result=json.loads(okf.okf_browse(0))
    assert [d['id'] for d in result['documents']]==['alpha/deep/one','beta/two']
    assert result['ordering']=='source_id_not_relevance'
    item={'origin_wave':0,'predictor_concepts':['Synthetic'],'source_ids':['alpha/deep/one'],
          'concept_origins':[{'concept':'Synthetic','packet_id':result['packet_id'],'source_id':'alpha/deep/one','evidence_quote':'Synthetic only.'}]}
    assert validate(item,plan)[0]['source_text_sha256']
    assert json.loads(okf.okf_browse(0,domain='invented concept'))['error']
    assert json.loads(okf.okf_browse(0,offset=2))['documents']==[]
    assert json.loads(okf.okf_browse(0,text_offset=3))['documents'][0]['text_offset']==3
    plan['no_knowledge_condition']=True;config.write_text(json.dumps(plan))
    assert 'error' in json.loads(okf.okf_browse(0))


def test_hypothesis_topic_search_to_citable_read(bundle, monkeypatch, tmp_path):
    import asyncio
    from memstara.pipeline.blind_exploration import dispatch
    from memstara.pipeline.okf_concept_origin import VERSION, validate

    plan = {"run_tag": "search-test", "question_concept_origin_policy": VERSION,
            "hypothesis_policy": {"okf_topic_search": True}}
    config = tmp_path / "config.json"
    config.write_text(json.dumps(plan))
    monkeypatch.setenv("MEMSTARA_RUN_CONFIG", str(config))
    monkeypatch.setenv("MEMSTARA_OKF_FIELDS", "branch=a")

    async def read(name, arguments):
        return json.loads(getattr(okf, name)(**arguments))

    def invoke(name, arguments, settings=plan):
        return asyncio.run(dispatch(None, {}, settings, 0, name, arguments, read))

    hits = invoke("okf_search", {"queries": "synthetic", "domain": "alpha"})
    assert "packet_id" not in hits
    source = hits["results"][0]["hits"][0]["id"]
    assert source == "alpha/deep/one"
    packet = invoke("okf_browse", {"source_id": source})
    doc, = packet["documents"]
    assert doc["id"] == source and "Synthetic only." in doc["text"]
    origin = dict(concept="Synthetic", evidence_quote="Synthetic only.", source_id=source, packet_id=packet["packet_id"])
    assert validate(dict(origin_wave=0, predictor_concepts=["Synthetic"], concept_origins=[origin], source_ids=[source]), plan)[0]["source_id"] == source
    for ref in ["beta/two", "../beta/two", "/etc/passwd", "missing"]:
        assert "packet_id" not in invoke("okf_browse", {"source_id": ref})
    assert "error" in invoke("okf_search", {"queries": "synthetic"}, {})
    assert "error" in invoke("okf_browse", {"source_id": source}, {})


def test_proposal_path_citations_from_real_browse_to_report(bundle, monkeypatch):
    from memstara import path_reporting
    from memstara.pipeline.feature_audit import proposal_path_candidates
    from memstara.pipeline.okf_concept_origin import VERSION, validate

    plan = {"run_tag": "citation-test", "question_concept_origin_policy": VERSION,
            "path_reporting_policy": path_reporting.VERSION,
            "hypothesis_policy": {"okf_topic_search": True, "concept_path_citations": True}}
    config = bundle / "config.json"
    config.write_text(json.dumps(plan))
    monkeypatch.setenv("MEMSTARA_RUN_CONFIG", str(config))
    graph = "beta/two"
    (bundle / (graph + ".md")).write_text(
        "---\ntitle: Predictions\ntype: Predicted Edges\n---\n"
        "| overall rank | source | target |\n|---|---|---|\n| 1 | Synthetic | Beta |\n"
    )
    packet = json.loads(okf.okf_browse(0, source_id=graph))
    doc, = packet["documents"]
    path, = doc["visible_paths"]
    assert path["status"] == "predicted" and path["row"]["target"] == "Beta"
    offset = doc["text"].index("| 1 |") + 2
    partial = json.loads(okf.okf_browse(0, source_id=graph, text_offset=offset))
    assert not partial["documents"][0]["visible_paths"]

    source = "alpha/deep/one"
    (bundle / (source + ".md")).write_text("---\ntitle: Study\ntype: Literature Evidence\n---\nSynthetic only.\n")
    text = json.loads(okf.okf_browse(0, source_id=source))
    assert not text["documents"][0]["visible_paths"]
    ref = dict(packet_id=packet["packet_id"], source_id=graph, path_id=path["path_id"], reason="Links the two concepts.")
    origin = dict(concept="Synthetic", evidence_quote="Synthetic only.", source_id=source,
                  packet_id=text["packet_id"], path_citations=[ref])
    item = dict(origin_wave=0, predictor_concepts=["Synthetic"], concept_origins=[origin], source_ids=[source, graph])
    checked, = validate(item, plan)
    assert checked["document_type"] == "Literature Evidence"
    assert validate({**item, "concept_origins": [checked]}, plan) == [checked]
    assert proposal_path_candidates(checked, doc["text"])[0] == "predicted"
    task = dict(run_tag=plan["run_tag"], trial=0, task_id=1,
                evaluation={"feature_mapping": [{"concept_id": 7, "concept_origin": checked}]})
    report = path_reporting.handoff(plan, task)["evidence"]
    assert report["disclosure_required"] and report["concept_origins"] == [checked]
    for bad in [dict(path_id="unknown"), dict(packet_id=partial["packet_id"]), dict(reason=" "),
                dict(packet_id=json.loads(okf.okf_browse(1, source_id=graph))["packet_id"])]:
        origin["path_citations"] = [{**ref, **bad}]
        with pytest.raises(ValueError):
            validate(item, plan)
    origin["path_citations"] = []
    checked, = validate(item, plan)
    assert proposal_path_candidates(checked, "Synthetic only.")[1] == "Source text only"
    del origin["path_citations"]
    with pytest.raises(ValueError, match="path_citations"):
        validate(item, plan)


@pytest.mark.parametrize("fields,expected", [
    ({"type": "Metapath Schema"}, "observed"),
    ({"type": "Metapath Evidence", "terminus": "Beta"}, "unknown"),
    ({"type": "Literature"}, None),
])
def test_metapath_source_semantics_and_document_local_ids(fields, expected):
    from memstara.path_inventory import visible_paths

    body = ("All 2 instances are edges present in AddictionKB. No predicted edge is used.\n"
            "| # | origin (HIV) | bridge |\n|---|---|---|\n| 1 | Alpha | A |\n| 1 | Alpha | B |\n")
    paths = visible_paths(body, fields, 0, len(body))
    if expected is None:
        assert paths == []
    else:
        assert [p["path_id"] for p in paths] == ["line-4", "line-5"]
        assert all(p["status"] == expected for p in paths)
        assert visible_paths(body, fields, body.index("Alpha"), len(body) - 3) == []
