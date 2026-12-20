from concurrent.futures import ThreadPoolExecutor
import threading
import subprocess

import pytest
from fastapi.testclient import TestClient

from api.main import app
from api.patches import PatchError, _apply_diff, validate_patch
from api.search import chunks
from api.snapshots import record

def fixture(text="def f():\n    return 1\n"):
    snapshot = {"repository":"a/b", "commit":"a" * 40, "sample":False, "files":[record("src/example.py", text.encode())]}
    evidence = chunks(snapshot)
    item = next(c for c in evidence if c["symbol"] == "f")
    return snapshot, [item]

def edit(evidence, old="return 1", new="return 2"):
    return {"evidence_id":evidence[0]["id"], "old_text":old, "new_text":new}

@pytest.mark.parametrize("text", ["def f():\n    return 1\n", "def f():\r\n    return 1\r\n", "def f():\n    return 1"])
def test_patch_reconstructs_lf_crlf_and_no_final_newline(text):
    snapshot, evidence = fixture(text)
    patch = validate_patch(snapshot, evidence, [edit(evidence)])
    diff = patch["diff"].decode()
    assert _apply_diff(text, diff, "src/example.py") == text.replace("return 1", "return 2")
    assert patch["verification"] == {"source_lines_verified":True, "patch_matches_snapshot":True, "syntax_checked":True, "tests_run":False}

@pytest.mark.parametrize("text", ["def f():\n    return 1\n", "def f():\r\n    return 1\r\n", "def f():\n    return 1"])
def test_generated_patch_applies_to_disposable_fixture(tmp_path, text):
    snapshot, evidence = fixture(text)
    patch = validate_patch(snapshot, evidence, [edit(evidence)])
    path = tmp_path / "src" / "example.py"
    path.parent.mkdir()
    path.write_bytes(text.encode())
    result = subprocess.run(["git", "-c", "core.autocrlf=false", "apply", "--whitespace=nowarn", "-"], input=patch["diff"], cwd=tmp_path, capture_output=True)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert path.read_bytes() == text.replace("return 1", "return 2").encode()

def test_rejects_ambiguous_overlapping_and_forged():
    snapshot, evidence = fixture("def f():\n    x = 1\n    x = 1\n    return x\n")
    with pytest.raises(PatchError, match="exactly once"):
        validate_patch(snapshot, evidence, [edit(evidence, "x = 1", "x = 2")])
    with pytest.raises(PatchError, match="overlap"):
        validate_patch(snapshot, evidence, [edit(evidence, "return x", "return 3"), edit(evidence, "turn x", "turn 2")])
    with pytest.raises(PatchError, match="unavailable evidence"):
        validate_patch(snapshot, evidence, [{**edit(evidence), "evidence_id":"forged"}])

def test_rejects_syntax_secret_and_mixed_line_endings():
    snapshot, evidence = fixture()
    with pytest.raises(PatchError, match="syntax"):
        validate_patch(snapshot, evidence, [edit(evidence, "return 1", "return (")])
    with pytest.raises(PatchError, match="secret"):
        validate_patch(snapshot, evidence, [edit(evidence, "return 1", 'return "ghp_abcdefghijklmnopqrstuvwxyz123456"')])
    bad, chunks_ = fixture("def f():\r\n    return 1\n")
    with pytest.raises(PatchError, match="line endings"):
        validate_patch(bad, chunks_, [edit(chunks_)])

def setup_proposal(client):
    csrf = client.get("/api/session").json()["csrf_token"]
    snapshot = client.post("/api/snapshots", json={"sample":True,"task":"Page 1 returns records 11-20 when page size is 10"}).json()
    response = client.post(f"/api/snapshots/{snapshot['snapshot_id']}/investigate", headers={"X-CSRF-Token":csrf}, json={"provider":"replay","mode":"fix"})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "awaiting_decision", body
    return csrf, body["proposal"]

def test_approval_requires_session_digest_and_csrf_and_preserves_bytes():
    client = TestClient(app)
    csrf, proposal = setup_proposal(client)
    path = f"/api/proposals/{proposal['id']}"
    assert client.get(path + "/patch").status_code == 403
    assert client.post(path + "/decision", json={"digest":proposal["digest"],"decision":"approve"}).status_code == 403
    assert client.post(path + "/decision", headers={"X-CSRF-Token":csrf}, json={"digest":"0"*64,"decision":"approve"}).status_code == 409
    other = TestClient(app)
    other_csrf = other.get("/api/session").json()["csrf_token"]
    assert other.post(path + "/decision", headers={"X-CSRF-Token":other_csrf}, json={"digest":proposal["digest"],"decision":"approve"}).status_code == 404
    assert client.post(path + "/decision", headers={"X-CSRF-Token":csrf}, json={"digest":proposal["digest"],"decision":"approve"}).json()["state"] == "approved"
    assert client.get(path + "/patch").content == proposal["diff"].encode()
    assert client.post(path + "/decision", headers={"X-CSRF-Token":csrf}, json={"digest":proposal["digest"],"decision":"reject"}).status_code == 409

def test_concurrent_decisions_only_one_wins():
    client = TestClient(app)
    csrf, proposal = setup_proposal(client)
    path = f"/api/proposals/{proposal['id']}"
    barrier = threading.Barrier(2)
    def decide(value):
        barrier.wait()
        return client.post(path + "/decision", headers={"X-CSRF-Token":csrf}, json={"digest":proposal["digest"],"decision":value}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(decide, ["approve", "reject"]))
    assert sorted(results) == [200, 409]

def test_rejection_and_explanation_cannot_download():
    client = TestClient(app)
    csrf, proposal = setup_proposal(client)
    path = f"/api/proposals/{proposal['id']}"
    assert client.post(path + "/decision", headers={"X-CSRF-Token":csrf}, json={"digest":proposal["digest"],"decision":"reject"}).status_code == 200
    assert client.get(path + "/patch").status_code == 403
    snap = client.post("/api/snapshots", json={"sample":True,"task":"page"}).json()
    explain = client.post(f"/api/snapshots/{snap['snapshot_id']}/investigate", headers={"X-CSRF-Token":csrf}, json={"provider":"replay","mode":"explain"}).json()
    assert "proposal" not in explain

def test_review_rejection_does_not_create_proposal(monkeypatch):
    import api.main as main
    class Rejected:
        def __init__(self, provider): pass
        def run(self, snapshot, task, mode):
            return {"status":"insufficient_evidence", "review":{"verdict":"revise"}, "export_available":False}
    monkeypatch.setattr(main, "Orchestrator", Rejected)
    client = TestClient(app)
    csrf = client.get("/api/session").json()["csrf_token"]
    snap = client.post("/api/snapshots", json={"sample":True,"task":"page"}).json()
    result = client.post(f"/api/snapshots/{snap['snapshot_id']}/investigate", headers={"X-CSRF-Token":csrf}, json={"provider":"replay","mode":"fix"}).json()
    assert result["status"] == "insufficient_evidence" and "proposal" not in result
