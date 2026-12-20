import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

import api.main as main
import api.jobs as jobs
from api.store import Store

@pytest.fixture
def client_and_store(tmp_path, monkeypatch):
    store = Store(tmp_path / "runs.db")
    worker = jobs.Worker(store, main.github, threading.Lock())
    monkeypatch.setattr(main, "store", store)
    monkeypatch.setattr(main, "worker", worker)
    return TestClient(main.app), store

def start(client, mode="fix"):
    token = client.get("/api/session").json()["csrf_token"]
    response = client.post("/api/runs", headers={"X-CSRF-Token":token}, json={"task":"Page 1 returns records 11-20 when page size is 10", "sample":True, "provider":"replay", "mode":mode})
    assert response.status_code == 202
    return token, response.json()["run_id"]

def wait_for(client, run_id, expected):
    deadline = time.monotonic()+15
    while time.monotonic()<deadline:
        data = client.get("/api/runs/"+run_id).json()
        if data["status"] in expected: return data
        time.sleep(.05)
    pytest.fail("Run did not finish: " + str(data["status"]))

def test_runs_persist_review_approval_and_deletion(client_and_store, tmp_path, monkeypatch):
    client, store = client_and_store
    csrf, run_id = start(client)
    result = wait_for(client,run_id,{"awaiting_decision","failed","proposal_invalid"})
    assert result["status"] == "awaiting_decision", result
    proposal = result["result"]["proposal"]
    events = client.get('/api/runs/'+run_id+'/events?after=0').json()['events']
    assert [e['sequence'] for e in events] == list(range(1,len(events)+1))
    assert any(e['stage']=='exploring' for e in events)
    assert client.get('/api/runs/'+run_id+'/events?after='+str(events[-1]['sequence'])).json()['events'] == []
    evidence_id = result['ranking']['enhanced'][0]['id']
    assert client.get('/api/runs/'+run_id+'/evidence/'+evidence_id).status_code == 200
    assert client.get('/api/runs/'+run_id+'/evidence/forged').status_code == 404
    assert any(item['id'] == run_id for item in client.get('/api/runs').json()['runs'])
    other = TestClient(main.app); other.get('/api/session')
    assert other.get('/api/runs/'+run_id).status_code == 404
    assert other.get('/api/runs').json()['runs'] == []
    # Reopen the same database and retain the cookie: session and proposal survive.
    reopened = Store(tmp_path / 'runs.db')
    monkeypatch.setattr(main, 'store', reopened)
    restored = client.get('/api/runs/'+run_id).json()
    assert restored['result']['proposal']['digest'] == proposal['digest']
    path = '/api/proposals/'+proposal['id']
    assert client.get(path+'/patch').status_code == 403
    assert client.post(path+'/decision', headers={'X-CSRF-Token':csrf}, json={'digest':proposal['digest'],'decision':'approve'}).json()['state'] == 'approved'
    assert client.get(path+'/patch').content == proposal['diff'].encode()
    assert client.get('/api/runs/'+run_id).json()['result']['proposal']['state'] == 'approved'
    assert client.delete('/api/runs/'+run_id, headers={'X-CSRF-Token':csrf}).status_code == 200
    assert client.get(path+'/patch').status_code == 404
    with reopened.db() as db:
        assert db.execute('SELECT count(*) FROM files WHERE run_id=?',(run_id,)).fetchone()[0] == 0
        assert db.execute('SELECT count(*) FROM chunks WHERE run_id=?',(run_id,)).fetchone()[0] == 0

def test_cancellation_discards_inflight_result(client_and_store, monkeypatch):
    client, store = client_and_store
    entered, release = threading.Event(), threading.Event()
    original = jobs.ReplayProvider
    class Slow(original):
        def call(self,*args,**kwargs):
            entered.set(); release.wait(10)
            return super().call(*args,**kwargs)
    monkeypatch.setattr(jobs,'ReplayProvider',Slow)
    csrf, run_id = start(client)
    try:
        assert entered.wait(10)
        assert client.post('/api/runs/'+run_id+'/cancel', headers={'X-CSRF-Token':csrf}, json={}).json()['status'] == 'cancelled'
        release.set()
        main.worker.queue.join()
        result = client.get('/api/runs/'+run_id).json()
        assert result['status'] == 'cancelled' and result['result'] is None
    finally:
        release.set()

def test_interrupted_runs_are_marked_on_restart(tmp_path):
    store = Store(tmp_path/'runs.db')
    session, _ = store.session(None)
    run_id = store.create_run(session,{'task':'x'})
    store.event(run_id,'analyzing','Working')
    store.interrupted()
    assert store.load(run_id,session)['status'] == 'interrupted'
    assert store.events(run_id,0)[-1]['stage'] == 'interrupted'

def test_secret_task_rejected_before_storage(client_and_store):
    client, store = client_and_store
    token = client.get('/api/session').json()['csrf_token']
    response = client.post('/api/runs',headers={'X-CSRF-Token':token},json={'task':'api_key="supersecretvalue"','sample':True,'provider':'replay'})
    assert response.status_code == 400
    with store.db() as db:
        assert db.execute('SELECT count(*) FROM runs').fetchone()[0] == 0

def test_rejected_proposal_remains_denied_and_cannot_change(client_and_store):
    client, _ = client_and_store
    csrf, run_id = start(client)
    result = wait_for(client,run_id,{'awaiting_decision','failed'})
    assert result['status'] == 'awaiting_decision'
    proposal = result['result']['proposal']; path = '/api/proposals/'+proposal['id']
    assert client.post(path+'/decision',headers={'X-CSRF-Token':csrf},json={'digest':'0'*64,'decision':'approve'}).status_code == 409
    assert client.post(path+'/decision',headers={'X-CSRF-Token':csrf},json={'digest':proposal['digest'],'decision':'reject'}).json()['state'] == 'rejected'
    assert client.get(path+'/patch').status_code == 403
    assert client.post(path+'/decision',headers={'X-CSRF-Token':csrf},json={'digest':proposal['digest'],'decision':'approve'}).status_code == 409
    assert client.get('/api/runs/'+run_id).json()['status'] == 'rejected'

def test_durable_simultaneous_decisions_are_atomic(client_and_store):
    client, _ = client_and_store
    csrf, run_id = start(client)
    result = wait_for(client,run_id,{'awaiting_decision','failed'})
    assert result['status'] == 'awaiting_decision'
    proposal = result['result']['proposal']; path = '/api/proposals/'+proposal['id']+'/decision'
    barrier = threading.Barrier(2)
    def choose(action):
        barrier.wait()
        return client.post(path,headers={'X-CSRF-Token':csrf},json={'digest':proposal['digest'],'decision':action}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(choose,['approve','reject']))
    assert sorted(statuses) == [200,409]

def test_empty_snapshot_returns_insufficient_evidence(client_and_store, monkeypatch):
    client, _ = client_and_store
    monkeypatch.setattr(jobs,'sample',lambda _: {'repository':'offline/empty','commit':'empty','sample':True,'files':[],'coverage':{'eligible':0,'fetched':0,'excluded':0,'unavailable':0,'not_fetched':0,'partial':False}})
    _, run_id = start(client, mode='explain')
    result = wait_for(client,run_id,{'insufficient_evidence','failed'})
    assert result['status'] == 'insufficient_evidence'
    assert result['result']['design']['follow_up_question']
