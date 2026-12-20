import copy
import json
from collections import Counter

import pytest

from api.agents import ReplayProvider
from evals.manual import aggregate, prepare
from evals.run import citation_counts, load_cases, offline_case, recall, run_live

def test_frozen_cases_have_required_coverage_and_exclude_answer_keys():
    cases, _ = load_cases()
    assert Counter(case['split'] for case in cases) == {'development':4,'heldout':8}
    assert Counter(case['kind'] for case in cases) == {'explanation':4,'localized_defect':4,'multi_file':2,'missing_evidence':2}
    assert {case['project'] for case in cases} == {'pagination','billing','inventory'}
    for case in cases:
        snapshot, _, _ = offline_case(case)
        assert all(not file['path'].startswith('evals/') for file in snapshot['files'])
        assert set(case['expected_files']) <= {file['path'] for file in snapshot['files']}

def test_recall_uses_first_five_distinct_files_and_excludes_missing_labels():
    ranking = [{'path':p} for p in ['a','a','b','c','d','e','f']]
    assert recall(ranking,['a','f']) == .5
    assert recall(ranking,[]) is None

def test_live_comparison_sends_tasks_but_not_answer_keys_to_role_calls():
    cases, _ = load_cases()
    case = next(c for c in cases if c['id'] == 'P02')
    snapshot, ranking, _ = offline_case(case)
    class Observed(ReplayProvider):
        def __init__(self): self.roles=[]
        def call(self,role,payload,schema,repair,timeout):
            self.roles.append(role)
            data=json.dumps(payload)
            assert 'required_facts' not in data and 'regression_checks' not in data and 'expected_files' not in data
            return super().call(role,payload,schema,repair,timeout)
    provider = Observed()
    result = run_live(case,snapshot,ranking,provider)
    assert provider.roles == ['designer','analyst','explorer','designer','reviewer']
    assert result['baseline']['calls'] == 1
    assert result['enhanced_initial']['calls'] == 3
    assert result['full']['calls'] == 4
    assert result['enhanced_initial']['evidence']
    assert result['full']['export_available'] is False

def test_citation_counts_ids_and_ranges_not_factual_support():
    evidence=[{'id':'a','start':4,'end':6}]
    design={'claims':[{'citations':[{'evidence_id':'a','start':4,'end':5},{'evidence_id':'a','start':1,'end':5},{'evidence_id':'bad','start':4,'end':5}]}]}
    assert citation_counts(design,evidence) == {'numerator':1,'denominator':3}

def test_blinded_review_and_explicit_denominators():
    cases, frozen = load_cases()
    case = next(c for c in cases if c['id'] == 'P02')
    fake={'status':'completed','design':None,'evidence':[]}
    report={'mode':'live_claude','cases_sha256':frozen['cases_sha256'],'records':[{'id':case['id'],'live':{'baseline':copy.deepcopy(fake),'enhanced_initial':copy.deepcopy(fake),'full':copy.deepcopy(fake)}}]}
    review, mapping=prepare(report,42)
    assert len(review['items']) == 3
    assert all('configuration' not in item and 'case_id' not in item for item in review['items'])
    item=review['items'][0]; item['scores']['diagnosis']=2; item['claims_reviewed']=3; item['claims_supported']=2
    config=mapping['mapping'][item['review_id']]['configuration']
    summary=aggregate(review,mapping)
    assert summary[config]['scores']['diagnosis'] == {'mean':2.0,'denominator':1}
    assert summary[config]['supported_claims'] == {'numerator':2,'denominator':3}
    assert summary[config]['applicable_patches']['denominator'] == 0
    item['scores']['scope']=3
    with pytest.raises(ValueError,match='Scores'):
        aggregate(review,mapping)


def test_fixture_hash_order_is_cross_platform_and_detects_changes(tmp_path, monkeypatch):
    import hashlib
    import evals.run as runner

    folder = tmp_path / "fixtures" / "example"
    (folder / "catalog").mkdir(parents=True)
    (folder / "README.md").write_bytes(b"readme\n")
    (folder / "catalog" / "api.py").write_bytes(b"source\n")
    monkeypatch.setattr(runner, "ROOT", tmp_path)

    digest = hashlib.sha256()
    for name, content in [("catalog/api.py", b"source\n"), ("README.md", b"readme\n")]:
        digest.update(name.encode() + b"\0" + hashlib.sha256(content).digest())
    assert runner.fixture_digest("example") == digest.hexdigest()
    (folder / "catalog" / "api.py").write_bytes(b"changed\n")
    assert runner.fixture_digest("example") != digest.hexdigest()
