"""Local source viewer for bounded snapshots."""
import secrets
import threading
import queue
from collections import OrderedDict
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .snapshots import GitHub, SnapshotError, sample, SECRET, parse_repository, valid_ref
from .search import search
from .agents import ClaudeProvider, Orchestrator, ReplayProvider, WorkflowError
from .config import read_settings
from .patches import PatchError, validate_patch
from .store import Store, ACTIVE
from .jobs import Worker

app = FastAPI(title="RepoPilot", docs_url=None, redoc_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])
WEB_ROOT = Path(__file__).resolve().parents[1] / "web"
app.mount("/assets", StaticFiles(directory=str(WEB_ROOT / "client" / "dist" / "assets"), check_dir=False), name="assets")
github = GitHub(token=read_settings().get("GITHUB_TOKEN"))
snapshots = OrderedDict()
investigation_lock = threading.Lock()
state_lock = threading.Lock()
sessions = {}
proposals = OrderedDict()
store = Store(Path(__file__).resolve().parents[1] / ".repopilot" / "data.db")
store.interrupted()
worker = Worker(store, github, investigation_lock)

@app.get("/api/session")
def get_session(request: Request):
    session_id = request.cookies.get("repopilot_session")
    session_id, csrf = store.session(session_id)
    response = JSONResponse({"csrf_token": csrf})
    response.set_cookie("repopilot_session", session_id, httponly=True, samesite="strict", path="/")
    response.headers["Cache-Control"] = "no-store"
    return response

def require_session(request: Request, csrf=False):
    session_id = request.cookies.get("repopilot_session")
    token = store.csrf(session_id)
    if token is None:
        raise HTTPException(status_code=403, detail="Session is missing or expired.")
    if csrf:
        supplied = request.headers.get("x-csrf-token", "")
        if not supplied.isascii() or not secrets.compare_digest(supplied, token):
            raise HTTPException(status_code=403, detail="Invalid session token.")
    return session_id

class SnapshotRequest(BaseModel):
    repository: str = Field(default="", max_length=300)
    ref: str | None = Field(default=None, max_length=255)
    task: str = Field(default="", max_length=4000)
    sample: bool = True

@app.get("/")
def index():
    built = WEB_ROOT / "client" / "dist" / "index.html"
    return FileResponse(built if built.is_file() else WEB_ROOT / "index.html")

@app.post("/api/snapshots")
def create_snapshot(request: SnapshotRequest):
    try:
        snapshot = sample(request.task) if request.sample else github.load(request.repository, request.ref, request.task)
        ranking = search(snapshot, request.task)
        all_chunks = ranking.pop("_chunks")
        snapshot_id = secrets.token_urlsafe(24)
        snapshots[snapshot_id] = {"snapshot": snapshot, "chunks": {c["id"]: c for c in all_chunks}, "task": request.task}
        while len(snapshots) > 20:
            snapshots.popitem(last=False)
        return {**snapshot, "snapshot_id": snapshot_id, "ranking": ranking}
    except SnapshotError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None

class SearchRequest(BaseModel):
    analyst_terms: str = Field(default="", max_length=1000)

@app.post("/api/snapshots/{snapshot_id}/search")
def search_snapshot(snapshot_id: str, request: SearchRequest):
    stored = snapshots.get(snapshot_id)
    if not stored:
        raise HTTPException(status_code=404, detail="Snapshot not found or expired.")
    # Treat follow-up terms as potentially sensitive before indexing or returning them.
    from .snapshots import SECRET
    if SECRET.search(request.analyst_terms):
        raise HTTPException(status_code=400, detail="Remove potential secrets from search terms.")
    result = search(stored["snapshot"], stored["task"], request.analyst_terms)
    result.pop("_chunks")
    return result

@app.get("/api/snapshots/{snapshot_id}/evidence/{evidence_id}")
def get_evidence(snapshot_id: str, evidence_id: str):
    stored = snapshots.get(snapshot_id)
    chunk = stored["chunks"].get(evidence_id) if stored else None
    if not chunk:
        raise HTTPException(status_code=404, detail="Excerpt not found in this snapshot.")
    snapshot = stored["snapshot"]
    link = None
    if not snapshot["sample"]:
        repository = "/".join(quote(segment, safe="") for segment in snapshot["repository"].split("/"))
        path = "/".join(quote(segment, safe="") for segment in chunk["path"].split("/"))
        link = f"https://github.com/{repository}/blob/{snapshot['commit']}/{path}#L{chunk['start']}-L{chunk['end']}"
    return {**chunk, "repository": snapshot["repository"], "commit": snapshot["commit"], "github_url": link}

class InvestigationRequest(BaseModel):
    provider: Literal["replay", "claude"]
    mode: Literal["explain", "fix"] = "explain"

@app.post("/api/snapshots/{snapshot_id}/investigate")
def investigate(snapshot_id: str, request: InvestigationRequest, http_request: Request):
    session_id = require_session(http_request, csrf=True)
    stored = snapshots.get(snapshot_id)
    if not stored:
        raise HTTPException(status_code=404, detail="Snapshot not found or expired.")
    if request.provider == "replay" and not stored["snapshot"]["sample"]:
        raise HTTPException(status_code=400, detail="Replay is only available for the offline sample.")
    if not investigation_lock.acquire(blocking=False):
        raise HTTPException(status_code=429, detail="Another investigation is running; try again when it finishes.")
    try:
        provider = ReplayProvider() if request.provider == "replay" else ClaudeProvider()
        result = Orchestrator(provider).run(stored["snapshot"], stored["task"], request.mode)
        if result["status"] == "proposal_unverified" and request.mode == "fix":
            try:
                verified = validate_patch(stored["snapshot"], result["evidence"], result["design"]["replacements"])
                proposal_id = secrets.token_urlsafe(24)
                with state_lock:
                    proposals[proposal_id] = {**verified, "session_id":session_id, "state":"awaiting_decision"}
                    while len(proposals) > 100: proposals.popitem(last=False)
                result["status"] = "awaiting_decision"
                result["proposal"] = {"id":proposal_id, "base_sha":verified["base_sha"], "digest":verified["digest"], "diff":verified["diff"].decode("utf-8"), "verification":verified["verification"]}
                result["events"].append({"sequence":len(result["events"])+1, "stage":"awaiting_decision", "message":"Patch checks completed; waiting for your decision.", "elapsed_ms":result["events"][-1]["elapsed_ms"]})
            except PatchError as error:
                result["status"] = "proposal_invalid"
                result["patch_error"] = str(error)
        return result
    except WorkflowError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    finally:
        investigation_lock.release()

class DecisionRequest(BaseModel):
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    decision: Literal["approve", "reject"]

@app.post("/api/proposals/{proposal_id}/decision")
def decide_proposal(proposal_id: str, decision: DecisionRequest, request: Request):
    session_id = require_session(request, csrf=True)
    if store.proposal(proposal_id,session_id):
        state = store.decide(proposal_id,session_id,decision.digest,decision.decision)
        if state == "stale": raise HTTPException(status_code=409, detail="Proposal digest is stale or invalid.")
        if state == "decided": raise HTTPException(status_code=409, detail="A decision has already been recorded.")
        if state == "missing": raise HTTPException(status_code=404, detail="Proposal not found.")
        return {"state":state}
    with state_lock:
        proposal = proposals.get(proposal_id)
        if not proposal or proposal["session_id"] != session_id:
            raise HTTPException(status_code=404, detail="Proposal not found.")
        if not secrets.compare_digest(proposal["digest"], decision.digest):
            raise HTTPException(status_code=409, detail="Proposal digest is stale or invalid.")
        if proposal["state"] != "awaiting_decision":
            raise HTTPException(status_code=409, detail="A decision has already been recorded.")
        proposal["state"] = "approved" if decision.decision == "approve" else "rejected"
        state = proposal["state"]
    return {"state":state}

@app.get("/api/proposals/{proposal_id}/patch")
def download_patch(proposal_id: str, request: Request):
    session_id = require_session(request)
    saved = store.proposal(proposal_id,session_id)
    if saved:
        if saved["state"] != "approved":
            raise HTTPException(status_code=403, detail="Patch download requires approval.")
        return Response(saved["diff"], media_type="text/x-diff", headers={"Content-Disposition":"attachment; filename=\"repopilot.patch\"", "Cache-Control":"no-store", "X-Content-Type-Options":"nosniff"})
    with state_lock:
        proposal = proposals.get(proposal_id)
        if not proposal or proposal["session_id"] != session_id:
            raise HTTPException(status_code=404, detail="Proposal not found.")
        if proposal["state"] != "approved":
            raise HTTPException(status_code=403, detail="Patch download requires approval.")
        patch = proposal["diff"]
    return Response(patch, media_type="text/x-diff", headers={"Content-Disposition":"attachment; filename=\"repopilot.patch\"", "Cache-Control":"no-store", "X-Content-Type-Options":"nosniff"})

class RunRequest(BaseModel):
    repository: str = Field(default="", max_length=300)
    ref: str | None = Field(default=None, max_length=255)
    task: str = Field(min_length=1, max_length=4000)
    sample: bool = True
    provider: Literal["replay", "claude"]
    mode: Literal["explain", "fix"] = "explain"

@app.post("/api/runs", status_code=202)
def create_run(body: RunRequest, request: Request):
    session_id = require_session(request, csrf=True)
    if SECRET.search(body.task):
        raise HTTPException(status_code=400, detail="Remove potential secrets from the task.")
    if body.provider == "replay" and not body.sample:
        raise HTTPException(status_code=400, detail="Replay is only available for the offline sample.")
    if not body.sample:
        try:
            parse_repository(body.repository)
            if body.ref and not valid_ref(body.ref): raise SnapshotError("Invalid branch or commit reference.")
        except SnapshotError as error:
            raise HTTPException(status_code=400, detail=str(error)) from None
    run_id = store.create_run(session_id,body.model_dump())
    try:
        worker.submit(run_id)
    except queue.Full:
        store.cancel(run_id,session_id); store.delete(run_id,session_id)
        raise HTTPException(status_code=429, detail="The investigation queue is full.") from None
    return {"run_id":run_id}

@app.get("/api/runs")
def list_runs(request: Request):
    return {"runs":store.list_runs(require_session(request))}

def own_run(run_id, request):
    session_id = require_session(request)
    run = store.load(run_id,session_id)
    if not run: raise HTTPException(status_code=404, detail="Investigation not found.")
    return run

@app.get("/api/runs/{run_id}")
def get_run(run_id: str, request: Request):
    run = own_run(run_id,request)
    run.pop("session_id")
    return run

@app.get("/api/runs/{run_id}/events")
def run_events(run_id: str, request: Request, after: int = 0):
    own_run(run_id,request)
    if after < 0: raise HTTPException(status_code=400, detail="Invalid event cursor.")
    return {"events":store.events(run_id,after)}

@app.get("/api/runs/{run_id}/evidence/{evidence_id}")
def run_evidence(run_id: str, evidence_id: str, request: Request):
    run = own_run(run_id,request)
    item = store.evidence(run_id,evidence_id)
    if not item: raise HTTPException(status_code=404, detail="Excerpt not found in this investigation.")
    snapshot = run["snapshot"]
    link = None
    if snapshot and not snapshot["sample"]:
        repo = "/".join(quote(segment,safe="") for segment in snapshot["repository"].split("/"))
        path = "/".join(quote(segment,safe="") for segment in item["path"].split("/"))
        link = f"https://github.com/{repo}/blob/{snapshot['commit']}/{path}#L{item['start']}-L{item['end']}"
    return {**item,"github_url":link}

@app.post("/api/runs/{run_id}/cancel")
def cancel_run(run_id: str, request: Request):
    session_id = require_session(request,csrf=True)
    result = store.cancel(run_id,session_id)
    if result == "missing": raise HTTPException(status_code=404, detail="Investigation not found.")
    if result == "finished": raise HTTPException(status_code=409, detail="Investigation has already finished.")
    return {"status":result}

@app.delete("/api/runs/{run_id}")
def delete_run(run_id: str, request: Request):
    session_id = require_session(request,csrf=True)
    result = store.delete(run_id,session_id)
    if result == "missing": raise HTTPException(status_code=404, detail="Investigation not found.")
    if result == "active": raise HTTPException(status_code=409, detail="Cancel the investigation before deleting it.")
    return {"status":result}
