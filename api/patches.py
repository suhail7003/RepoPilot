"""Validate replacements and construct a byte-preserving patch in memory."""
import difflib
import hashlib
import re
import subprocess
import sys
from pathlib import PurePosixPath

from .search import WORKER
from .snapshots import SECRET

class PatchError(Exception):
    pass

def safe_path(path):
    parts = path.split("/")
    return bool(re.fullmatch(r"[A-Za-z0-9_./-]+", path) and all(p not in ("", ".", "..") and not p.startswith(".") for p in parts) and PurePosixPath(path).suffix == ".py")

def newline_style(text):
    if "\r" in text.replace("\r\n", "") or ("\r\n" in text and "\n" in text.replace("\r\n", "")):
        raise PatchError("Mixed or unsupported line endings.")
    return "\r\n" if "\r\n" in text else "\n"

def _diff(old, new, path):
    lines = difflib.unified_diff(old.splitlines(keepends=True), new.splitlines(keepends=True), fromfile="a/"+path, tofile="b/"+path, lineterm="\n")
    output = []
    for line in lines:
        output.append(line)
        if line[:1] in (" ", "+", "-") and not line.endswith("\n"):
            output.append("\n\\ No newline at end of file\n")
    return "".join(output)

def _apply_diff(original, diff, path):
    """Independently reconstruct a file from its unified diff, rejecting mismatches."""
    rows = diff.splitlines(keepends=True)
    if len(rows) < 3 or rows[0] != "--- a/"+path+"\n" or rows[1] != "+++ b/"+path+"\n":
        raise PatchError("Patch headers do not match the source path.")
    source = original.splitlines(keepends=True)
    out, cursor, i = [], 0, 2
    header = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
    while i < len(rows):
        match = header.match(rows[i])
        if not match:
            raise PatchError("Invalid patch hunk.")
        old_start = int(match.group(1))
        old_count = int(match.group(2) or "1")
        new_count = int(match.group(4) or "1")
        target = old_start if old_count == 0 else old_start - 1
        if target < cursor or target > len(source): raise PatchError("Invalid patch position.")
        out.extend(source[cursor:target]); cursor = target; i += 1
        consumed = produced = 0
        while i < len(rows) and not rows[i].startswith("@@ "):
            row = rows[i]
            if row[:1] not in (" ", "+", "-"): raise PatchError("Invalid patch line.")
            marker, content = row[0], row[1:]
            if i + 1 < len(rows) and rows[i + 1] == "\\ No newline at end of file\n":
                if not content.endswith("\n"): raise PatchError("Invalid newline marker.")
                content = content[:-1]; i += 1
            if marker != "+":
                if cursor >= len(source) or source[cursor] != content: raise PatchError("Patch does not match pinned source.")
                cursor += 1; consumed += 1
            if marker != "-":
                out.append(content); produced += 1
            i += 1
        if consumed != old_count or produced != new_count: raise PatchError("Patch hunk counts do not match.")
    out.extend(source[cursor:])
    return "".join(out)

def validate_patch(snapshot, evidence, replacements):
    if not replacements: raise PatchError("No changes were proposed.")
    by_id = {e["id"]:e for e in evidence}
    files = {f["path"]: f for f in snapshot["files"]}
    grouped = {}
    for edit in replacements:
        chunk = by_id.get(edit.get("evidence_id"))
        if not chunk: raise PatchError("Replacement references unavailable evidence.")
        path = chunk["path"]
        source = files.get(path)
        if not source or not safe_path(path) or source["blob_sha"] != chunk["blob_sha"]:
            raise PatchError("Replacement does not refer to an eligible pinned Python file.")
        original = source["text"]
        raw = original.encode("utf-8")
        blob_sha = hashlib.sha1(b"blob " + str(len(raw)).encode("ascii") + b"\0" + raw).hexdigest()
        if blob_sha != source["blob_sha"]:
            raise PatchError("Pinned source does not match its blob SHA.")
        line_ending = newline_style(original)
        lines = original.splitlines(keepends=True)
        start, end = chunk["start"], chunk["end"]
        if not (1 <= start <= end <= len(lines)) or "".join(lines[start-1:end]) != chunk["text"]:
            raise PatchError("Evidence does not match the pinned source lines.")
        old, new = edit.get("old_text"), edit.get("new_text")
        if not isinstance(old, str) or not old or not isinstance(new, str) or "\x00" in old or "\x00" in new:
            raise PatchError("Replacement contains invalid text.")
        if SECRET.search(new): raise PatchError("Replacement may contain a secret.")
        if "\r" in new.replace("\r\n", ""): raise PatchError("Replacement has unsupported line endings.")
        new = new.replace("\r\n", "\n").replace("\n", line_ending)
        matches = [m.start() for m in re.finditer("(?=" + re.escape(old) + ")", chunk["text"])]
        if len(matches) != 1: raise PatchError("Replacement must match exactly once within its cited lines.")
        offset = sum(len(line) for line in lines[:start-1]) + matches[0]
        if original[offset:offset+len(old)] != old: raise PatchError("Replacement does not match the source.")
        grouped.setdefault(path, []).append((offset, offset+len(old), new))
    if len(grouped) > 3: raise PatchError("A proposal may change at most three Python files.")
    patches, changed_lines = [], 0
    for path, edits in sorted(grouped.items()):
        original = files[path]["text"]
        edits.sort()
        if any(edits[i][0] < edits[i-1][1] for i in range(1, len(edits))):
            raise PatchError("Replacement ranges overlap.")
        updated = original
        for start, end, new in reversed(edits): updated = updated[:start] + new + updated[end:]
        if updated.endswith("\n") != original.endswith("\n"):
            raise PatchError("Replacement changes the original final newline.")
        newline_style(updated)
        if SECRET.search(updated): raise PatchError("Updated source may contain a secret.")
        patch = _diff(original, updated, path)
        if not patch: continue
        for opcode, a, b, c, d in difflib.SequenceMatcher(a=original.splitlines(), b=updated.splitlines(), autojunk=False).get_opcodes():
            if opcode != "equal": changed_lines += b-a+d-c
        if _apply_diff(original, patch, path).encode("utf-8") != updated.encode("utf-8"):
            raise PatchError("Patch does not reconstruct the proposed bytes.")
        try:
            check = subprocess.run([sys.executable, "-I", str(WORKER)], input=updated.encode("utf-8"), capture_output=True, timeout=3, check=True)
            import json
            if "error" in json.loads(check.stdout): raise PatchError("Proposed source failed the syntax check.")
        except (subprocess.SubprocessError, OSError, ValueError):
            raise PatchError("The syntax check could not complete.") from None
        patches.append(patch)
    if changed_lines > 150: raise PatchError("A proposal may change at most 150 added and removed lines.")
    if not patches: raise PatchError("The proposed replacements do not change the source.")
    diff = "".join(patches).encode("utf-8")
    digest = hashlib.sha256(snapshot["commit"].encode("ascii") + b"\0" + diff).hexdigest()
    return {"base_sha":snapshot["commit"], "diff":diff, "digest":digest, "verification":{"source_lines_verified":True, "patch_matches_snapshot":True, "syntax_checked":True, "tests_run":False}}
