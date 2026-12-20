"""Read the small set of local settings without executing the .env file."""
import os
from pathlib import Path

ENV_PATH = Path(__file__).resolve().parents[1] / ".env"
ALLOWED = {"ANTHROPIC_API_KEY", "ANTHROPIC_MODEL", "GITHUB_TOKEN"}
DEFAULT_MODEL = "claude-haiku-5-5"

def read_settings(path=ENV_PATH):
    values = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key, value = key.strip(), value.strip()
            if key not in ALLOWED:
                continue
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            values[key] = value
    for key in ALLOWED:
        if key in os.environ:
            values[key] = os.environ[key]
    values.setdefault("ANTHROPIC_MODEL", DEFAULT_MODEL)
    return values
