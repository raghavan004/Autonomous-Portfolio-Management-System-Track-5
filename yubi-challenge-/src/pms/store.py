"""A small JSON document store: atomic user file plus an append-only activity log."""
import json
import os
import threading
import time
from collections import deque
from pathlib import Path


class JsonStore:
    """Single-process only. Passwords are never stored, only salted hashes."""

    def __init__(self, directory):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.users_path = self.dir / "users.json"
        self.log_path = self.dir / "activity.jsonl"
        self.lock = threading.Lock()

    def load_users(self):
        if not self.users_path.exists():
            return {}
        raw = json.loads(self.users_path.read_text())
        return {u: (bytes.fromhex(d["salt"]), bytes.fromhex(d["hash"])) for u, d in raw.items()}

    def save_users(self, users):
        body = json.dumps({u: {"salt": s.hex(), "hash": h.hex()} for u, (s, h) in users.items()},
                          indent=1)
        self.write_private(self.users_path, body)

    def write_private(self, path, text):
        """Write to a temp file, then rename, so a crash cannot leave half a file."""
        with self.lock:
            tmp = path.with_suffix(".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as fh:
                fh.write(text)
            os.replace(tmp, path)

    def log(self, user, action, detail=""):
        record = dict(ts=time.strftime("%Y-%m-%dT%H:%M:%S"), user=user[:40], action=action,
                      detail=detail[:200])
        with self.lock, open(self.log_path, "a") as fh:
            fh.write(json.dumps(record) + "\n")

    def recent(self, n=100):
        if not self.log_path.exists():
            return []
        with self.lock, open(self.log_path) as fh:
            tail = deque(fh, maxlen=n)
        out = []
        for line in reversed(tail):
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out
