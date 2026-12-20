"""Run frozen retrieval checks or explicitly requested live evaluations.

Never supplies labels, answer keys, or evaluation-specific rules to a model.
Live mode sends tasks and retrieved public fixture source to Anthropic.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections import Counter
from pathlib import Path

from api.agents import ClaudeProvider, Orchestrator, PROMPT_VERSION, WorkflowError
from api.search import MAX_EVIDENCE_CHARS, MAX_EXCERPTS, search
from api.snapshots import fixture

ROOT = Path(__file__).resolve().parents[1]

def fixture_digest(name):
    folder = ROOT / "fixtures" / name
    digest = hashlib.sha256()
    # Preserve the original Windows freeze order on every platform.
    # Break case-fold ties explicitly so the order is deterministic.
    for path in sorted(folder.rglob("*"), key=lambda p: (p.relative_to(folder).as_posix().lower(), p.relative_to(folder).as_posix())):
        if path.is_file() and not any(part.startswith(".") or part == "__pycache__" for part in path.relative_to(folder).parts) and path.suffix in (".py", ".md"):
            digest.update(path.relative_to(folder).as_posix().encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()

def load_cases():
    cases_path = ROOT / "evals" / "cases.json"
    frozen = json.loads((ROOT / "evals" / "frozen.json").read_text(encoding="utf-8"))
    if hashlib.sha256(cases_path.read_bytes()).hexdigest() != frozen["cases_sha256"]:
        raise ValueError("Case labels changed after freezing; evaluation stopped.")
    for name, expected in frozen["fixture_sha256"].items():
        if fixture_digest(name) != expected:
            raise ValueError("Fixture changed after freezing: " + name)
    document = json.loads(cases_path.read_text(encoding="utf-8"))
    cases = document["cases"]
    if len(cases) != 12 or len({c["id"] for c in cases}) != 12:
        raise ValueError("Expected twelve uniquely identified cases.")
    return cases, frozen

def distinct_files(ranking, limit=5):
    paths = list(dict.fromkeys(item["path"] for item in ranking))
    return paths[:limit]

def recall(ranking, expected):
    if not expected: return None
    return len(set(distinct_files(ranking)) & set(expected)) / len(set(expected))

def evidence_for(ranking, all_chunks):
    by_id = {c["id"]:c for c in all_chunks}
    chosen, size = [], 0
    for item in ranking:
        chunk = by_id[item["id"]]
        if len(chosen) >= MAX_EXCERPTS: break
        if size + len(chunk["text"]) > MAX_EVIDENCE_CHARS: continue
        chosen.append(chunk); size += len(chunk["text"])
    return chosen

def citation_counts(design, evidence):
    allowed = {item["id"]:item for item in evidence}
    valid = total = 0
    for claim in (design or {}).get("claims", []):
        for citation in claim.get("citations", []):
            total += 1
            chunk = allowed.get(citation.get("evidence_id"))
            if chunk and chunk["start"] <= citation.get("start",0) <= citation.get("end",0) <= chunk["end"]:
                valid += 1
    return {"numerator":valid, "denominator":total}

def offline_case(case):
    snapshot = fixture(case["project"], case["task"])
    ranking = search(snapshot, case["task"])
    return snapshot, ranking, {
        "id":case["id"], "project":case["project"], "split":case["split"], "kind":case["kind"],
        "expected_abstention":case["expected_abstention"], "snapshot":snapshot["commit"],
        "baseline_top5":distinct_files(ranking["baseline"]),
        "baseline_recall_at_5":recall(ranking["baseline"],case["expected_files"]),
        "enhanced_without_analyst_top5":distinct_files(ranking["enhanced"]),
        "enhanced_without_analyst_recall_at_5":recall(ranking["enhanced"],case["expected_files"]),
    }

def run_live(case, snapshot, ranking, provider):
    # Only task, mode and source evidence enter the model; the case labels stay local.
    baseline_evidence = evidence_for(ranking["baseline"], ranking["_chunks"])
    baseline_agent = Orchestrator(provider)
    baseline = {"status":"failed", "design":None, "evidence":[], "calls":0, "usage":{}, "elapsed_ms":0}
    try:
        design = baseline_agent.call("designer", {"task":case["task"],"mode":case["mode"],"brief":None,"trace":None,"excerpts":baseline_evidence}, baseline_evidence)
        if case["mode"] == "explain" and design.replacements:
            raise WorkflowError("Explanation-only baseline returned replacements.")
        baseline.update(status="completed",design=design.model_dump(),evidence=baseline_agent.last_shown["designer"])
    except WorkflowError as error:
        baseline["error"] = str(error)
    baseline.update(calls=baseline_agent.calls,usage=baseline_agent.usage,elapsed_ms=round((time.monotonic()-baseline_agent.started)*1000))
    checkpoints = {}
    full_agent = Orchestrator(provider,on_checkpoint=lambda name,value: checkpoints.update({name:value}))
    full = full_agent.run(snapshot,case["task"],case["mode"])
    full["elapsed_ms"] = round((time.monotonic()-full_agent.started)*1000)
    initial = checkpoints.get("initial_design")
    if initial:
        initial["status"] = "completed"
        initial["recall_at_5"] = recall(initial["ranking"],case["expected_files"])
        initial["citation_validity"] = citation_counts(initial["design"],initial["evidence"])
    baseline["citation_validity"] = citation_counts(baseline["design"],baseline["evidence"])
    full["citation_validity"] = citation_counts(full.get("design"),full.get("designer_evidence", []))
    return {"baseline":baseline,"enhanced_initial":initial or {"status":"not_reached"},"full":full}

def summarize(records):
    by_split = {}
    for split in sorted({r["split"] for r in records}):
        rows = [r for r in records if r["split"] == split]
        result = {"cases":len(rows), "kinds":dict(Counter(r["kind"] for r in rows))}
        for name in ("baseline_recall_at_5","enhanced_without_analyst_recall_at_5"):
            values = [r[name] for r in rows if r[name] is not None]
            result[name] = {"mean":sum(values)/len(values) if values else None, "denominator":len(values)}
        if any("live" in row for row in rows):
            result["live"] = {}
            for config in ("baseline", "enhanced_initial", "full"):
                outputs = [row["live"][config] for row in rows if "live" in row]
                citations = [output.get("citation_validity", {"numerator":0,"denominator":0}) for output in outputs]
                valid, total = sum(c["numerator"] for c in citations), sum(c["denominator"] for c in citations)
                checkpoints = [output["recall_at_5"] for output in outputs if output.get("recall_at_5") is not None]
                result["live"][config] = {"runs":len(outputs), "statuses":dict(Counter(output["status"] for output in outputs)), "citation_validity":{"numerator":valid,"denominator":total}, "calls":sum(output.get("calls",0) for output in outputs), "input_tokens":sum(output.get("usage",{}).get("input_tokens",0) for output in outputs), "output_tokens":sum(output.get("usage",{}).get("output_tokens",0) for output in outputs), "elapsed_ms":sum(output.get("elapsed_ms",0) for output in outputs)}
                if config == "enhanced_initial":
                    result["live"][config]["recall_at_5"] = {"mean":sum(checkpoints)/len(checkpoints) if checkpoints else None,"denominator":len(checkpoints)}
        by_split[split] = result
    return by_split

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--offline",action="store_true",help="Retrieval only; no model calls or network.")
    group.add_argument("--live",action="store_true",help="Run real Claude calls; sends source to Anthropic and incurs charges.")
    parser.add_argument("--split",choices=["development","heldout","all"],default="development")
    parser.add_argument("--case",help="Run one case ID, subject to the chosen split.")
    parser.add_argument("--output",help="Optional local JSON output; may contain model output and source excerpts.")
    args = parser.parse_args(argv)
    try:
        cases, frozen = load_cases()
        selected = [c for c in cases if (args.split == "all" or c["split"] == args.split) and (not args.case or c["id"] == args.case)]
        if not selected: raise ValueError("No cases matched the selection.")
        provider = ClaudeProvider() if args.live else None
        records = []
        for case in selected:
            snapshot, ranking, record = offline_case(case)
            if args.live:
                record["live"] = run_live(case,snapshot,ranking,provider)
            records.append(record)
        report = {"evaluation_version":frozen["version"],"cases_sha256":frozen["cases_sha256"],"mode":"live_claude" if args.live else "offline_retrieval_only","model":provider.model if provider else None,"settings":{"prompt_version":PROMPT_VERSION,"structured_output":True,"max_input_tokens":6144,"max_output_tokens":1536,"max_excerpts":8,"max_calls_per_workflow":8,"thinking":"disabled"} if provider else None,"summary":summarize(records),"records":records,"limitations":["Correctness, citation support, patch applicability and abstention quality require human scoring.","Citation validity checks ID and range only, not factual support.","Enhanced offline retrieval has no analyst terms and is not the live full-workflow checkpoint.","Original fixtures only; the pinned public-project case remains pending."]}
        text = json.dumps(report,indent=2,ensure_ascii=False)
        if args.output:
            out = Path(args.output)
            out.parent.mkdir(parents=True,exist_ok=True)
            with out.open("x",encoding="utf-8",newline="\n") as file:
                file.write(text+"\n")
            print("Saved evaluation report to " + str(out))
            if args.live:
                for record in records:
                    statuses = ", ".join(name + "=" + value["status"] for name,value in record["live"].items())
                    print(record["id"] + ": " + statuses)
        else:
            print(text)
        return 0
    except (ValueError, WorkflowError, OSError) as error:
        print("Evaluation stopped: " + str(error),file=sys.stderr)
        return 2

if __name__ == "__main__":
    raise SystemExit(main())
