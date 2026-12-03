"""Update keys in the app's .env without touching the rest of it.

Keeps comments, order and the other keys; appends new keys at the end; writes
atomically with the file's own permissions (0600 for a fresh file, since .env
holds the bot token). Values are written double-quoted with \\ and " escaped,
which python-dotenv reads back exactly.
"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

_KEY = re.compile(r"[A-Z][A-Z0-9_]*")
_LINE_KEY = re.compile(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")


def quote(value: str) -> str:
    if any(c in value for c in "\r\n\0"):
        raise ValueError("value with a line break")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def update_env(path: Path | str, updates: dict[str, str]) -> None:
    path = Path(path)
    for k in updates:
        if not _KEY.fullmatch(k):
            raise ValueError(f"bad key {k!r}")
    try:
        lines = path.read_text().splitlines()
        mode = path.stat().st_mode & 0o777
    except FileNotFoundError:
        lines, mode = [], 0o600

    pending = dict(updates)
    out = []
    for line in lines:
        m = _LINE_KEY.match(line)
        if m and m.group(1) in updates:
            key = m.group(1)
            if key in pending:            # first occurrence: replace in place
                out.append(f"{key}={quote(pending.pop(key))}")
            continue                      # later duplicates of an updated key: drop
        out.append(line)
    for key, value in pending.items():
        out.append(f"{key}={quote(value)}")

    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".env.tmp-")
    try:
        with os.fdopen(fd, "w") as f:
            f.write("\n".join(out) + "\n")
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def has_key(path: Path | str, key: str) -> bool:
    """Whether .env sets key to something non-empty (the value itself is never shown)."""
    try:
        text = Path(path).read_text()
    except OSError:
        return False
    for line in text.splitlines():
        m = _LINE_KEY.match(line)
        if m and m.group(1) == key:
            value = line.split("=", 1)[1].strip().strip('"').strip("'")
            return bool(value)
    return False
