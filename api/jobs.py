"""One bounded local worker; repository source is only read, never executed."""
import queue
import threading
from .agents import ClaudeProvider, Orchestrator, ReplayProvider, WorkflowError
from .patches import PatchError, validate_patch
from .search import search
from .snapshots import SnapshotError, sample

class Worker:
    def __init__(self, store, github, shared_lock, capacity=8):
        self.store, self.github, self.shared_lock = store, github, shared_lock
        self.queue = queue.Queue(maxsize=capacity)
        self.thread = threading.Thread(target=self._loop, name="repopilot-worker", daemon=True)
        self.thread.start()

    def submit(self, run_id):
        self.queue.put_nowait(run_id)

    def _loop(self):
        while True:
            run_id = self.queue.get()
            try:
                self.process(run_id)
            finally:
                self.queue.task_done()

    def process(self, run_id):
        try:
            with self.shared_lock:
                run = self.store.load(run_id)
                if not run or run["status"] != "queued": return
                data = run["request"]
                if not self.store.event(run_id,"snapshotting","Loading the pinned snapshot."): return
                snapshot = sample(data["task"]) if data["sample"] else self.github.load(data["repository"],data["ref"],data["task"])
                if self.cancelled(run_id): return
                ranking = search(snapshot,data["task"])
                chunks = ranking.pop("_chunks")
                if not self.store.save_snapshot(run_id,snapshot,ranking,chunks): return
                if data["provider"] == "replay" and not data["sample"]:
                    raise WorkflowError("Replay is only available for the offline sample.")
                provider = ReplayProvider() if data["provider"] == "replay" else ClaudeProvider()
                def progress(stage, message, elapsed):
                    if stage not in ("queued","snapshotting","answered","proposal_unverified","insufficient_evidence","failed"):
                        self.store.event(run_id,stage,message,elapsed)
                result = Orchestrator(provider,on_event=progress,cancelled=lambda:self.cancelled(run_id)).run(snapshot,data["task"],data["mode"])
                if self.cancelled(run_id): return
                proposal = None
                if result["status"] == "proposal_unverified" and data["mode"] == "fix":
                    try:
                        proposal = validate_patch(snapshot,result["evidence"],result["design"]["replacements"])
                    except PatchError as error:
                        result["status"] = "proposal_invalid"; result["patch_error"] = str(error)
                self.store.finish(run_id,result,proposal)
        except (SnapshotError, WorkflowError) as error:
            self.store.finish(run_id,{"status":"failed","error":str(error),"export_available":False})
        except Exception:
            # Do not expose source, credentials, raw provider responses, or tracebacks.
            self.store.finish(run_id,{"status":"failed","error":"Investigation could not be completed.","export_available":False})

    def cancelled(self, run_id):
        run = self.store.load(run_id)
        return not run or run["status"] in ("cancelled","interrupted")
