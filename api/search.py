"""Snapshot-scoped, deterministic SQLite FTS retrieval."""
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

WORKER = Path(__file__).with_name("parse_worker.py")
MAX_EXCERPTS = 8
MAX_EVIDENCE_CHARS = 24000

def identifiers(text):
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text).replace("_", " ")
    return list(dict.fromkeys(x.lower() for x in re.findall(r"[A-Za-z][A-Za-z0-9]*", text) if len(x) > 1))

def parse(text):
    try:
        result = subprocess.run([sys.executable, "-I", str(WORKER)], input=text.encode("utf-8"), capture_output=True, timeout=3, check=True)
        return json.loads(result.stdout.decode("utf-8"))
    except (subprocess.SubprocessError, OSError, ValueError):
        return {"error": "Parser unavailable or timed out"}

def windows(start, end):
    while start <= end:
        stop = min(start + 59, end)
        yield start, stop
        if stop == end:
            break
        start += 50

def chunks(snapshot):
    result = []
    for file in sorted(snapshot["files"], key=lambda f: f["path"]):
        lines = file["text"].splitlines(keepends=True)
        if not lines:
            continue
        parsed = parse(file["text"]) if file["path"].endswith(".py") else {}
        definitions = parsed.get("definitions", [])
        ranges = [(d["start"], d["end"], d["name"], d["calls"]) for d in definitions]
        # Keep module-level imports and comments visible without duplicating definitions.
        covered = {line for d in definitions for line in range(d["start"], d["end"] + 1)}
        start = None
        for line in range(1, len(lines) + 2):
            if line <= len(lines) and line not in covered:
                if start is None: start = line
            elif start is not None:
                ranges.append((start, line - 1, "", [])); start = None
        for begin, end, symbol, calls in ranges:
            for first, last in windows(begin, end):
                text = "".join(lines[first - 1:last])
                identity = json.dumps([snapshot["repository"], snapshot["commit"], file["path"], file["blob_sha"], first, last, text], ensure_ascii=False, separators=(",", ":"))
                result.append({"id": hashlib.sha256(identity.encode()).hexdigest(), "path": file["path"], "blob_sha": file["blob_sha"], "start": first, "end": last, "text": text, "symbol": symbol, "calls": calls, "imports": parsed.get("imports", []), "parse_warning": parsed.get("error"), "edges_uncertain": bool(calls or parsed.get("imports"))})
    return sorted(result, key=lambda c: (c["path"], c["start"], c["end"], c["symbol"]))

def search(snapshot, task, analyst_terms=""):
    all_chunks = chunks(snapshot)
    if not all_chunks:
        return {"baseline": [], "enhanced": [], "evidence": [], "_chunks": []}
    db = sqlite3.connect(":memory:")
    db.execute("CREATE VIRTUAL TABLE source USING fts5(path, symbol, text)")
    for index, chunk in enumerate(all_chunks):
        def expanded(value): return value + " " + " ".join(identifiers(value))
        db.execute("INSERT INTO source(rowid,path,symbol,text) VALUES(?,?,?,?)", (index + 1, expanded(chunk["path"]), expanded(chunk["symbol"]), expanded(chunk["text"])))
    def bm25(query):
        terms = identifiers(query)[:64]
        if not terms: return []
        expression = " OR ".join('"' + term.replace('"', '""') + '"' for term in terms)
        rows = db.execute("SELECT rowid, bm25(source, 5.0, 4.0, 1.0) FROM source WHERE source MATCH ? ORDER BY 2, rowid", (expression,)).fetchall()
        return [row[0] - 1 for row in rows]
    baseline = bm25(task)
    added = bm25(task + " " + analyst_terms)
    query_terms = set(identifiers(task + " " + analyst_terms))
    exact = [i for i, c in enumerate(all_chunks) if query_terms & set(identifiers(c["symbol"]))]
    seeds = {all_chunks[i]["symbol"].split(".")[-1] for i in (baseline[:8] + exact) if all_chunks[i]["symbol"]}
    related = [i for i, c in enumerate(all_chunks) if seeds & set(c["calls"] + c["imports"])]
    scores, reasons = {}, {}
    for label, order in [("original question", baseline), ("expanded terms", added), ("symbol match", exact), ("possible caller or import", related)]:
        for position, index in enumerate(order, 1):
            scores[index] = scores.get(index, 0) + 1 / (60 + position)
            reasons.setdefault(index, []).append(label)
    def dedupe(order):
        chosen = []
        for i in order:
            c = all_chunks[i]
            if any(c["path"] == all_chunks[j]["path"] and max(0, min(c["end"], all_chunks[j]["end"]) - max(c["start"], all_chunks[j]["start"]) + 1) >= 0.8 * min(c["end"] - c["start"] + 1, all_chunks[j]["end"] - all_chunks[j]["start"] + 1) for j in chosen):
                continue
            chosen.append(i)
        return chosen
    enhanced = dedupe(sorted(scores, key=lambda i: (-scores[i], all_chunks[i]["path"], all_chunks[i]["start"])))
    baseline = dedupe(baseline)
    def summarize(order, include_reasons):
        return [{**{k: all_chunks[i][k] for k in ("id", "path", "blob_sha", "start", "end", "symbol", "parse_warning", "edges_uncertain")}, "reasons": reasons.get(i, []) if include_reasons else ["original question"]} for i in order]
    evidence, used = [], 0
    for i in enhanced:
        c = all_chunks[i]
        if len(evidence) >= MAX_EXCERPTS: break
        if used + len(c["text"]) > MAX_EVIDENCE_CHARS: continue
        evidence.append(c); used += len(c["text"])
    db.close()
    return {"baseline": summarize(baseline, False), "enhanced": summarize(enhanced, True), "evidence": evidence, "_chunks": all_chunks}
