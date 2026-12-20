import base64
import hashlib
import json

import httpx
import pytest

from api.snapshots import GitHub, SnapshotError, eligible, parse_repository, sample

def git_sha(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()

@pytest.mark.parametrize("value", ["../repo", "owner/../repo", "https://evil.com/a/b", "https://user@github.com/a/b", "https://github.com/a/b/extra", "a/%2e%2e", "a/b?x=1", "a\\b"])
def test_invalid_repositories(value):
    with pytest.raises(SnapshotError):
        parse_repository(value)

def test_sample_excludes_answer_and_preserves_contract():
    snapshot = sample("page pagination")
    paths = {f["path"] for f in snapshot["files"]}
    assert "catalog/pagination.py" in paths
    assert all("reference" not in path for path in paths)
    assert "one-based" in next(f["text"] for f in snapshot["files"] if f["path"] == "README.md")

@pytest.mark.parametrize("path,size", [(".env", 1), ("a/../x.py", 1), ("node_modules/x.py", 1), ("key.pem", 1), ("code.py", 131073), ("package-lock.json", 1)])
def test_excluded_paths(path, size):
    assert not eligible(path, size)

def test_pinned_tree_and_blob_and_get_only():
    commit, tree = "a" * 40, "b" * 40
    raw = b"def example():\n    return 1\n"
    blob = git_sha(raw)
    requests = []
    def handler(request):
        requests.append(request)
        path = request.url.path
        if path == "/repos/a/b": result = {"private": False, "default_branch": "main"}
        elif path.endswith("/commits/main"): result = {"sha": commit, "commit": {"tree": {"sha": tree}}}
        elif path.endswith("/git/trees/" + tree): result = {"truncated": False, "tree": [{"type":"blob", "mode":"100644", "path":"src/example.py", "sha":blob, "size":len(raw)}, {"type":"blob", "mode":"120000", "path":"link.py", "sha":blob, "size":len(raw)}]}
        elif path.endswith("/git/blobs/" + blob): result = {"encoding":"base64", "content":base64.b64encode(raw).decode()}
        else: return httpx.Response(404)
        return httpx.Response(200, json=result)
    github = GitHub(httpx.Client(transport=httpx.MockTransport(handler)))
    result = github.load("a/b", None, "example")
    assert result["commit"] == commit
    assert result["files"][0]["text"] == raw.decode()
    assert result["coverage"]["excluded"] == 1
    github.load("a/b", None, "example")
    assert sum("/git/blobs/" in r.url.path for r in requests) == 1
    assert all(r.method == "GET" and r.url.host == "api.github.com" for r in requests)

@pytest.mark.parametrize("status,headers,message", [(404, {}, "not found"), (403, {"x-ratelimit-remaining":"0", "x-ratelimit-reset":"123"}, "123"), (302, {"location":"https://evil.com"}, "redirects")])
def test_http_errors(status, headers, message):
    github = GitHub(httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(status, headers=headers))))
    with pytest.raises(SnapshotError, match=message):
        github.load("a/b", None, "task")

def test_reject_truncated_tree():
    def handler(request):
        if request.url.path == "/repos/a/b": return httpx.Response(200, json={"private":False, "default_branch":"main"})
        if "/commits/" in request.url.path: return httpx.Response(200, json={"sha":"a"*40,"commit":{"tree":{"sha":"b"*40}}})
        return httpx.Response(200, json={"truncated":True,"tree":[]})
    with pytest.raises(SnapshotError, match="truncated"):
        GitHub(httpx.Client(transport=httpx.MockTransport(handler))).load("a/b", None, "task")

def test_response_size_limit():
    github = GitHub(httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, content=b"x" * 101))))
    with pytest.raises(SnapshotError, match="size limit"):
        github.get("/test", limit=100)

def test_secret_task_rejected():
    with pytest.raises(SnapshotError, match="secret"):
        sample('api_key="abcdefghijk"')

def test_missing_ref_and_private_repository():
    def missing(request):
        if request.url.path == "/repos/a/b":
            return httpx.Response(200, json={"private":False, "default_branch":"main"})
        return httpx.Response(404)
    with pytest.raises(SnapshotError, match="not found"):
        GitHub(httpx.Client(transport=httpx.MockTransport(missing))).load("a/b", "missing", "task")
    with pytest.raises(SnapshotError, match="public"):
        GitHub(httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"private":True})))).load("a/b", None, "task")

def test_blob_rate_limit_is_reported():
    def handler(request):
        if request.url.path == "/repos/a/b": return httpx.Response(200, json={"private":False, "default_branch":"main"})
        if "/commits/" in request.url.path: return httpx.Response(200, json={"sha":"a"*40,"commit":{"tree":{"sha":"b"*40}}})
        if "/git/trees/" in request.url.path: return httpx.Response(200, json={"truncated":False,"tree":[{"type":"blob","mode":"100644","path":"x.py","sha":"c"*40,"size":10}]})
        return httpx.Response(403, headers={"x-ratelimit-remaining":"0", "x-ratelimit-reset":"123"})
    with pytest.raises(SnapshotError, match="123"):
        GitHub(httpx.Client(transport=httpx.MockTransport(handler))).load("a/b", None, "task")

def test_sensitive_blob_excluded():
    raw = b'api_key="abcdefghijk"\n'
    sha = git_sha(raw)
    def handler(request):
        if request.url.path == "/repos/a/b": return httpx.Response(200, json={"private":False, "default_branch":"main"})
        if "/commits/" in request.url.path: return httpx.Response(200, json={"sha":"a"*40,"commit":{"tree":{"sha":"b"*40}}})
        if "/git/trees/" in request.url.path: return httpx.Response(200, json={"truncated":False,"tree":[{"type":"blob","mode":"100644","path":"x.py","sha":sha,"size":len(raw)}]})
        return httpx.Response(200, json={"encoding":"base64", "content":base64.b64encode(raw).decode()})
    result = GitHub(httpx.Client(transport=httpx.MockTransport(handler))).load("a/b", None, "task")
    assert result["files"] == []
    assert result["coverage"]["excluded"] == 1
    assert result["coverage"]["unavailable"] == 0
