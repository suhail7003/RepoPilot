"""Local SQLite storage for session-scoped investigations."""
import json
import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path

ACTIVE = ("queued", "snapshotting", "analyzing", "exploring", "designing", "reviewing")

class Store:
    def __init__(self, path):
        self.path = str(path)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, csrf TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, session_id TEXT NOT NULL, status TEXT NOT NULL,
              request TEXT NOT NULL, snapshot TEXT, ranking TEXT, result TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP,
              FOREIGN KEY(session_id) REFERENCES sessions(id));
            CREATE TABLE IF NOT EXISTS events(run_id TEXT NOT NULL, seq INTEGER NOT NULL, stage TEXT NOT NULL,
              message TEXT NOT NULL, elapsed_ms INTEGER NOT NULL, PRIMARY KEY(run_id,seq),
              FOREIGN KEY(run_id) REFERENCES runs(id) ON DELETE CASCADE);
            CREATE TABLE IF NOT EXISTS files(run_id TEXT NOT NULL, path TEXT NOT NULL, blob_sha TEXT NOT NULL, text TEXT NOT NULL,
              PRIMARY KEY(run_id,path), FOREIGN KEY(run_id) REFERENCES runs(id) ON DELETE CASCADE);
            CREATE TABLE IF NOT EXISTS chunks(run_id TEXT NOT NULL, id TEXT NOT NULL, payload TEXT NOT NULL,
              PRIMARY KEY(run_id,id), FOREIGN KEY(run_id) REFERENCES runs(id) ON DELETE CASCADE);
            CREATE TABLE IF NOT EXISTS proposals(id TEXT PRIMARY KEY, run_id TEXT NOT NULL, session_id TEXT NOT NULL,
              state TEXT NOT NULL, digest TEXT NOT NULL, base_sha TEXT NOT NULL, diff BLOB NOT NULL, verification TEXT NOT NULL,
              FOREIGN KEY(run_id) REFERENCES runs(id) ON DELETE CASCADE);
            """)

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA secure_delete=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def session(self, session_id):
        with self.db() as db:
            row = db.execute("SELECT csrf FROM sessions WHERE id=?", (session_id,)).fetchone() if session_id else None
            if row: return session_id, row["csrf"]
            session_id, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            db.execute("INSERT INTO sessions VALUES(?,?)", (session_id, csrf))
            return session_id, csrf

    def csrf(self, session_id):
        with self.db() as db:
            row = db.execute("SELECT csrf FROM sessions WHERE id=?", (session_id,)).fetchone()
            return row["csrf"] if row else None

    def create_run(self, session_id, request):
        run_id = secrets.token_urlsafe(24)
        with self.db() as db:
            db.execute("INSERT INTO runs(id,session_id,status,request) VALUES(?,?,?,?)", (run_id,session_id,"queued",json.dumps(request)))
            db.execute("INSERT INTO events VALUES(?,?,?,?,?)", (run_id,1,"queued","Investigation queued.",0))
        return run_id

    def load(self, run_id, session_id=None):
        with self.db() as db:
            row = db.execute("SELECT * FROM runs WHERE id=?" + (" AND session_id=?" if session_id else ""), (run_id,session_id) if session_id else (run_id,)).fetchone()
            if not row: return None
            value = dict(row)
            for key in ("request", "snapshot", "ranking", "result"):
                value[key] = json.loads(value[key]) if value[key] else None
            return value

    def list_runs(self, session_id):
        with self.db() as db:
            rows = db.execute("SELECT id,status,request,created_at FROM runs WHERE session_id=? ORDER BY rowid DESC LIMIT 100", (session_id,)).fetchall()
            return [{"id":row["id"],"status":row["status"],"task":json.loads(row["request"])["task"],"created_at":row["created_at"]} for row in rows]

    def event(self, run_id, stage, message, elapsed_ms=0):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status FROM runs WHERE id=?", (run_id,)).fetchone()
            if not row or row["status"] not in ACTIVE: return False
            seq = db.execute("SELECT COALESCE(MAX(seq),0)+1 FROM events WHERE run_id=?", (run_id,)).fetchone()[0]
            db.execute("INSERT INTO events VALUES(?,?,?,?,?)", (run_id,seq,stage,message,elapsed_ms))
            if stage in ACTIVE: db.execute("UPDATE runs SET status=? WHERE id=?", (stage,run_id))
            return True

    def events(self, run_id, after):
        with self.db() as db:
            return [dict(row) for row in db.execute("SELECT seq AS sequence, stage, message, elapsed_ms FROM events WHERE run_id=? AND seq>? ORDER BY seq", (run_id,after))]

    def save_snapshot(self, run_id, snapshot, ranking, chunks):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status FROM runs WHERE id=?", (run_id,)).fetchone()
            if not row or row["status"] not in ACTIVE: return False
            # Source is scoped to this run; deleting the run cascades all source and evidence.
            summary = {k:v for k,v in snapshot.items() if k != "files"}
            db.execute("UPDATE runs SET snapshot=?, ranking=? WHERE id=?", (json.dumps(summary),json.dumps(ranking),run_id))
            db.executemany("INSERT INTO files VALUES(?,?,?,?)", [(run_id,f["path"],f["blob_sha"],f["text"]) for f in snapshot["files"]])
            db.executemany("INSERT INTO chunks VALUES(?,?,?)", [(run_id,c["id"],json.dumps(c)) for c in chunks])
            return True

    def evidence(self, run_id, evidence_id):
        with self.db() as db:
            row = db.execute("SELECT payload FROM chunks WHERE run_id=? AND id=?", (run_id,evidence_id)).fetchone()
            return json.loads(row["payload"]) if row else None

    def finish(self, run_id, result, proposal=None):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status,session_id FROM runs WHERE id=?", (run_id,)).fetchone()
            if not row or row["status"] not in ACTIVE: return False
            if proposal:
                proposal_id = secrets.token_urlsafe(24)
                db.execute("INSERT INTO proposals VALUES(?,?,?,?,?,?,?,?)", (proposal_id,run_id,row["session_id"],"awaiting_decision",proposal["digest"],proposal["base_sha"],proposal["diff"],json.dumps(proposal["verification"])))
                result["proposal"] = {"id":proposal_id,"digest":proposal["digest"],"base_sha":proposal["base_sha"],"diff":proposal["diff"].decode("utf-8"),"verification":proposal["verification"],"state":"awaiting_decision"}
                result["status"] = "awaiting_decision"
            db.execute("UPDATE runs SET status=?,result=? WHERE id=?", (result["status"],json.dumps(result),run_id))
            seq = db.execute("SELECT COALESCE(MAX(seq),0)+1 FROM events WHERE run_id=?", (run_id,)).fetchone()[0]
            elapsed = result.get("events", [{}])[-1].get("elapsed_ms", 0)
            db.execute("INSERT INTO events VALUES(?,?,?,?,?)", (run_id,seq,result["status"],"Investigation completed." if result["status"] != "failed" else result.get("error", "Investigation failed."),elapsed))
            return True

    def cancel(self, run_id, session_id):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status FROM runs WHERE id=? AND session_id=?", (run_id,session_id)).fetchone()
            if not row: return "missing"
            if row["status"] not in ACTIVE: return "finished"
            db.execute("UPDATE runs SET status='cancelled' WHERE id=?", (run_id,))
            seq = db.execute("SELECT COALESCE(MAX(seq),0)+1 FROM events WHERE run_id=?", (run_id,)).fetchone()[0]
            db.execute("INSERT INTO events VALUES(?,?,?,?,?)", (run_id,seq,"cancelled","Investigation cancelled.",0))
            return "cancelled"

    def delete(self, run_id, session_id):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status FROM runs WHERE id=? AND session_id=?", (run_id,session_id)).fetchone()
            if not row: return "missing"
            if row["status"] in ACTIVE: return "active"
            db.execute("DELETE FROM runs WHERE id=?", (run_id,))
            return "deleted"

    def interrupted(self):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            marks = ",".join("?" for _ in ACTIVE)
            ids = [r["id"] for r in db.execute(f"SELECT id FROM runs WHERE status IN ({marks})", ACTIVE)]
            for run_id in ids:
                db.execute("UPDATE runs SET status='interrupted' WHERE id=?", (run_id,))
                seq = db.execute("SELECT COALESCE(MAX(seq),0)+1 FROM events WHERE run_id=?", (run_id,)).fetchone()[0]
                db.execute("INSERT INTO events VALUES(?,?,?,?,?)", (run_id,seq,"interrupted","Server restarted before completion.",0))

    def proposal(self, proposal_id, session_id):
        with self.db() as db:
            row = db.execute("SELECT * FROM proposals WHERE id=? AND session_id=?", (proposal_id,session_id)).fetchone()
            return dict(row) if row else None

    def decide(self, proposal_id, session_id, digest, decision):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM proposals WHERE id=? AND session_id=?", (proposal_id,session_id)).fetchone()
            if not row: return "missing"
            if not secrets.compare_digest(row["digest"],digest): return "stale"
            if row["state"] != "awaiting_decision": return "decided"
            state = "approved" if decision == "approve" else "rejected"
            db.execute("UPDATE proposals SET state=? WHERE id=?", (state,proposal_id))
            # Keep the stored result in sync so refreshing shows the decision.
            run = db.execute("SELECT result FROM runs WHERE id=?", (row["run_id"],)).fetchone()
            result = json.loads(run["result"]); result["proposal"]["state"] = state; result["status"] = state
            db.execute("UPDATE runs SET status=?,result=? WHERE id=?", (state,json.dumps(result),row["run_id"]))
            return state
