from fastapi.testclient import TestClient

from api.main import app, snapshots
from api.search import chunks, search
from api.snapshots import record, sample

TASK = "Page 1 returns records 11-20 when the page size is 10. Explain the cause and propose the smallest fix."

def snapshot(files, commit="a" * 40):
    return {"repository": "owner/repo", "commit": commit, "sample": False, "files": [record(path, content.encode()) for path, content in files.items()]}

def test_sample_gate_and_determinism():
    fixture = sample(TASK)
    first = search(fixture, TASK)
    second = search(fixture, TASK)
    assert first == second
    paths = list(dict.fromkeys(result["path"] for result in first["enhanced"]))[:5]
    assert "catalog/pagination.py" in paths
    assert "catalog/service.py" in paths
    assert len(first["evidence"]) <= 8
    assert sum(len(item["text"]) for item in first["evidence"]) <= 24000
    assert all(item["reasons"] for item in first["enhanced"])

def test_parse_fallback_and_windows():
    contents = "def broken(:\n" + "line\n" * 130
    fixture = snapshot({"broken.py": contents, "manual.md": "first\nsecond\n"})
    broken = [c for c in chunks(fixture) if c["path"] == "broken.py"]
    assert [(c["start"], c["end"]) for c in broken] == [(1,60), (51,110), (101,131)]
    assert all(c["parse_warning"] for c in broken)
    result = search(fixture, 'line " OR *')
    assert len([c for c in result["enhanced"] if c["path"] == "broken.py"]) == 3

def test_excerpt_exact_lines_and_run_scope():
    client = TestClient(app)
    first = client.post("/api/snapshots", json={"sample": True, "task": TASK}).json()
    result = first["ranking"]["enhanced"][0]
    response = client.get(f"/api/snapshots/{first['snapshot_id']}/evidence/{result['id']}")
    excerpt = response.json()
    source = next(file["text"] for file in first["files"] if file["path"] == excerpt["path"])
    assert excerpt["text"] == "".join(source.splitlines(keepends=True)[excerpt["start"] - 1:excerpt["end"]])
    different = snapshot({"other.py": "def unrelated():\n    pass\n"})
    snapshots["other-run"] = {"snapshot": different, "chunks": {c["id"]: c for c in chunks(different)}, "task": "unrelated"}
    assert client.get(f"/api/snapshots/other-run/evidence/{result['id']}").status_code == 404
    assert client.get(f"/api/snapshots/{first['snapshot_id']}/evidence/forged").status_code == 404
    snapshots.pop("other-run")

def test_pinned_evidence_link():
    fixture = snapshot({"src/example.py": "def example():\n    return 1\n"})
    item = next(c for c in chunks(fixture) if c["symbol"] == "example")
    snapshots["remote-run"] = {"snapshot": fixture, "chunks": {item["id"]: item}, "task": "example"}
    result = TestClient(app).get(f"/api/snapshots/remote-run/evidence/{item['id']}").json()
    assert result["github_url"] == "https://github.com/owner/repo/blob/" + "a" * 40 + "/src/example.py#L1-L2"
    snapshots.pop("remote-run")
