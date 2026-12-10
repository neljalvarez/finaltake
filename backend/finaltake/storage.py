"""Project storage on local disk.

Each project gets a random id and its own directory. User-supplied filenames
are never used as paths: the original name is kept only as display metadata.
"""
from __future__ import annotations

import json
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .config import settings

_ID_RE = re.compile(r"^[a-f0-9]{32}$")
_lock = threading.RLock()


class ProjectNotFound(Exception):
    pass


def root() -> Path:
    p = Path(settings.data_dir)
    p.mkdir(parents=True, exist_ok=True)
    return p


def new_project_id() -> str:
    return uuid.uuid4().hex


def project_dir(pid: str) -> Path:
    if not _ID_RE.match(pid or ""):
        raise ProjectNotFound(pid)
    d = root() / pid
    if not d.is_dir():
        raise ProjectNotFound(pid)
    return d


def create_project_dir(pid: str) -> Path:
    if not _ID_RE.match(pid):
        raise ValueError("bad id")
    d = root() / pid
    d.mkdir(parents=True, exist_ok=False)
    (d / "exports").mkdir()
    return d


def safe_display_name(name: str | None) -> str:
    name = (name or "recording").replace("\\", "/").split("/")[-1]
    name = re.sub(r"[^\w .()\-]+", "_", name, flags=re.UNICODE).strip(" .") or "recording"
    return name[:120]


def write_json(path: Path, data: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with _lock:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
        tmp.replace(path)


def read_json(path: Path, default: Any = None) -> Any:
    with _lock:
        if not path.exists():
            return default
        return json.loads(path.read_text())


def delete_project(pid: str) -> None:
    d = project_dir(pid)
    shutil.rmtree(d, ignore_errors=True)


def cleanup_expired() -> int:
    """Delete projects older than the retention window. Returns count deleted."""
    if settings.retention_hours <= 0:
        return 0
    cutoff = time.time() - settings.retention_hours * 3600
    n = 0
    for d in root().iterdir():
        if d.is_dir() and _ID_RE.match(d.name):
            meta = read_json(d / "project.json", {}) or {}
            created = meta.get("created_at") or d.stat().st_mtime
            if created < cutoff:
                shutil.rmtree(d, ignore_errors=True)
                n += 1
        elif d.is_dir() and d.name.startswith("upload-"):
            if d.stat().st_mtime < time.time() - 3600:
                shutil.rmtree(d, ignore_errors=True)
    return n
