"""Read-only, bounded GitHub and local snapshots."""
import base64
import hashlib
import json
import re
from pathlib import Path, PurePosixPath
from urllib.parse import quote, urlsplit

import httpx

MAX_FILE = 128 * 1024
MAX_TOTAL = 2 * 1024 * 1024
MAX_TREE = 20000
MAX_FILES = 20
SHA = re.compile(r"^[0-9a-f]{40}$")
SEGMENT = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9_.-]*$")
SECRET = re.compile(r"(?i)(?:-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|(?:api[_-]?key|secret|password|token)\s*[=:]\s*['\"][^'\"\s]{8,}['\"])")
BLOCKED = {"node_modules", "vendor", "venv", "__pycache__", "dist", "build", "target", "site-packages", "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "uv.lock", "pipfile.lock"}
MANIFESTS = {"pyproject.toml", "setup.cfg", "requirements.txt", "dockerfile", "makefile"}

class SnapshotError(Exception):
    pass

class RateLimitError(SnapshotError):
    pass

class SensitiveSource(ValueError):
    pass

def parse_repository(value):
    if not value or value != value.strip() or any(c in value for c in "\\%?#"):
        raise SnapshotError("Use owner/repo or an HTTPS GitHub repository URL.")
    if "://" in value:
        url = urlsplit(value)
        if url.scheme != "https" or url.netloc.lower() != "github.com" or not url.path.startswith("/"):
            raise SnapshotError("Only HTTPS github.com repository URLs are supported.")
        value = url.path[1:]
    parts = value.split("/")
    if len(parts) != 2 or not all(SEGMENT.fullmatch(part) and part not in (".", "..") for part in parts):
        raise SnapshotError("Invalid repository name.")
    return tuple(parts)

def valid_ref(ref):
    return bool(ref and len(ref) <= 255 and re.fullmatch(r"[A-Za-z0-9_./-]+", ref) and not any(x in ref for x in ("..", "//", "@{")) and not ref.startswith((".", "/")) and not ref.endswith((".", "/")))

def eligible(path, size):
    p = PurePosixPath(path)
    return bool(path and "\\" not in path and not p.is_absolute() and all(part not in (".", "..") and not part.startswith(".") and part.lower() not in BLOCKED for part in p.parts) and p.suffix.lower() not in {".key", ".pem", ".p12", ".pfx", ".crt"} and (p.suffix.lower() in {".py", ".md", ".rst"} or p.name.lower() in MANIFESTS) and size <= MAX_FILE and not SECRET.search(path))

def rank(path, task):
    words = set(re.findall(r"[a-z][a-z0-9_]{2,}", task.lower()))
    return (-sum(word in path.lower() for word in words), 0 if path.lower().endswith(".py") else 1, path.lower())

def select_candidates(candidates, task):
    """Reserve half the download budget for paths related to initial matches."""
    ordered = sorted(candidates, key=lambda entry: rank(entry[0], task))
    initial = ordered[:10]
    remaining = ordered[10:]
    anchors = set()
    for path, _, _ in initial:
        p = PurePosixPath(path.lower())
        anchors.update(part for part in p.parts[:-1] if part not in {"src", "tests", "test", "lib"})
        anchors.update(word for word in re.split(r"[^a-z0-9]+", p.stem) if len(word) >= 3 and word not in {"test", "tests"})
    def related(entry):
        path = entry[0].lower()
        p = PurePosixPath(path)
        words = set(re.split(r"[^a-z0-9]+", p.stem)) | set(p.parts[:-1])
        shared = len(anchors & words)
        is_test = any(part in {"test", "tests"} for part in p.parts[:-1]) or p.name.startswith("test_")
        return (-shared, -int(is_test and shared > 0), *rank(path, task))
    remaining.sort(key=related)
    return initial + remaining

def record(path, raw, sha=None):
    if len(raw) > MAX_FILE or b"\0" in raw:
        raise ValueError("Invalid source")
    text = raw.decode("utf-8")
    if SECRET.search(text):
        raise SensitiveSource("Sensitive source")
    blob = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
    if sha and sha != blob:
        raise ValueError("Blob SHA mismatch")
    return {"path": path, "blob_sha": blob, "text": text}

def fixture(project, task):
    if SECRET.search(task):
        raise SnapshotError("Remove potential secrets from the task.")
    if project not in {"pagination", "billing", "inventory"}:
        raise SnapshotError("Unknown offline fixture.")
    root = Path(__file__).resolve().parents[1] / "fixtures" / project
    sources = []
    for path in root.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        if eligible(relative, path.stat().st_size):
            try:
                sources.append(record(relative, path.read_bytes()))
            except (ValueError, UnicodeError):
                continue
    sources.sort(key=lambda f: rank(f["path"], task))
    digest = hashlib.sha256("".join(x["path"] + x["blob_sha"] for x in sorted(sources, key=lambda f: f["path"])).encode()).hexdigest()
    return {"repository": "offline/" + project + "-sample", "commit": digest, "sample": True, "files": sources[:MAX_FILES], "coverage": {"eligible": len(sources), "fetched": min(len(sources), MAX_FILES), "excluded": 0, "unavailable": 0, "not_fetched": max(0, len(sources)-MAX_FILES), "partial": len(sources) > MAX_FILES}}

def sample(task):
    return fixture("pagination", task)

class GitHub:
    def __init__(self, client=None, token=None):
        self.client = client or httpx.Client(timeout=httpx.Timeout(10, connect=5), follow_redirects=False)
        self.token = token
        self.cache = {}

    def get(self, path, limit=16 * 1024 * 1024):
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        try:
            with self.client.stream("GET", "https://api.github.com" + path, headers=headers, follow_redirects=False) as response:
                if response.status_code in (403, 429) and response.headers.get("x-ratelimit-remaining") == "0":
                    raise RateLimitError("GitHub rate limit reached; reset Unix time: " + response.headers.get("x-ratelimit-reset", "unknown"))
                if response.status_code == 404:
                    raise SnapshotError("Repository, reference or object not found or inaccessible.")
                if response.status_code != 200:
                    raise SnapshotError(f"GitHub request failed (HTTP {response.status_code}); redirects are disabled.")
                data = bytearray()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > limit:
                        raise SnapshotError("GitHub response exceeded its size limit.")
                try:
                    return json.loads(data)
                except (ValueError, UnicodeError):
                    raise SnapshotError("Invalid GitHub response.") from None
        except httpx.HTTPError:
            raise SnapshotError("GitHub is unavailable or timed out.") from None

    def load(self, repository, ref, task):
        if SECRET.search(task):
            raise SnapshotError("Remove potential secrets from the task.")
        owner, repo = parse_repository(repository)
        base = "/repos/" + quote(owner, safe="") + "/" + quote(repo, safe="")
        meta = self.get(base)
        if not isinstance(meta, dict) or meta.get("private") is not False:
            raise SnapshotError("Only public repositories are supported.")
        ref = ref or meta.get("default_branch", "")
        if not valid_ref(ref):
            raise SnapshotError("Invalid branch or commit reference.")
        resolved = self.get(base + "/commits/" + quote(ref, safe=""))
        try:
            commit, tree = resolved["sha"], resolved["commit"]["tree"]["sha"]
            if not SHA.fullmatch(commit) or not SHA.fullmatch(tree):
                raise ValueError()
        except (KeyError, TypeError, ValueError):
            raise SnapshotError("Invalid commit metadata.") from None
        manifest = self.get(base + "/git/trees/" + tree + "?recursive=1")
        if not isinstance(manifest, dict) or manifest.get("truncated") is not False or not isinstance(manifest.get("tree"), list):
            raise SnapshotError("GitHub tree is truncated or invalid.")
        if len(manifest["tree"]) > MAX_TREE:
            raise SnapshotError("Repository tree exceeds 20,000 entries.")
        candidates, excluded = [], 0
        for item in manifest["tree"]:
            if not isinstance(item, dict) or item.get("type") != "blob" or item.get("mode") not in ("100644", "100755"):
                excluded += 1
                continue
            path, sha, size = item.get("path"), item.get("sha"), item.get("size")
            if not isinstance(path, str) or not isinstance(sha, str) or not SHA.fullmatch(sha) or not isinstance(size, int) or size < 0 or not eligible(path, size):
                excluded += 1
                continue
            candidates.append((path, sha, size))
        candidates = select_candidates(candidates, task)
        files, total, unavailable, scanned = [], 0, 0, 0
        for path, sha, size in candidates:
            if scanned == MAX_FILES:
                break
            scanned += 1
            if total + size > MAX_TOTAL:
                unavailable += 1
                continue
            try:
                raw = self.cache.get(sha)
                if raw is None:
                    blob = self.get(base + "/git/blobs/" + sha, MAX_FILE * 2 + 4096)
                    if blob.get("encoding") != "base64":
                        raise ValueError()
                    raw = base64.b64decode(blob["content"].replace("\n", ""), validate=True)
                if total + len(raw) > MAX_TOTAL:
                    raise ValueError()
                source = record(path, raw, sha)
                self.cache[sha] = raw
                files.append(source)
                total += len(raw)
            except RateLimitError:
                raise
            except SensitiveSource:
                excluded += 1
            except (SnapshotError, ValueError, UnicodeError, KeyError, TypeError, AttributeError):
                unavailable += 1
        return {"repository": owner + "/" + repo, "commit": commit, "sample": False, "files": files, "coverage": {"eligible": len(candidates), "fetched": len(files), "excluded": excluded, "unavailable": unavailable, "not_fetched": len(candidates)-scanned, "partial": True}}
