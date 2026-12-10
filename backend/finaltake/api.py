"""FinalTake HTTP API (FastAPI).

Run:  uvicorn finaltake.api:app --port 8000
"""
from __future__ import annotations

import logging
import re
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import audio, exports, pipeline, render, storage
from .config import settings
from .engine.timeline import PRESETS, build_timeline, resolve_settings
from .transcribe import engine_status

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("finaltake.api")

_EXPORT_NAME = re.compile(r"^[A-Za-z0-9 ._()\-]{1,160}\.(wav|mp3|m4a|srt|txt|json)$")
_rate: dict[str, deque] = defaultdict(deque)
SCRIPT_EXTS = {".txt", ".srt", ".vtt", ".md", ".text"}
MAX_SCRIPT_BYTES = 2 * 1024 * 1024


def _cleanup_loop():
    while True:
        try:
            n = storage.cleanup_expired()
            if n:
                log.info("Deleted %d expired project(s)", n)
        except Exception:  # noqa: BLE001
            log.exception("cleanup failed")
        time.sleep(1800)


@asynccontextmanager
async def lifespan(_app):
    storage.root()
    threading.Thread(target=_cleanup_loop, daemon=True).start()
    yield


app = FastAPI(title="FinalTake", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"],
)


@app.exception_handler(storage.ProjectNotFound)
async def _nf(_req, _exc):
    return JSONResponse({"detail": "Project not found. It may have been deleted or expired."}, status_code=404)


@app.exception_handler(audio.AudioError)
async def _ae(_req, exc):
    return JSONResponse({"detail": str(exc)}, status_code=422)


# ----------------------------------------------------------------------------- info


@app.get("/api/health")
def health():
    return {
        "ok": True,
        "engines": engine_status(),
        "limits": {"max_upload_mb": settings.max_upload_mb, "max_duration_min": settings.max_duration_s // 60,
                   "retention_hours": settings.retention_hours},
        "formats": sorted(e.lstrip(".") for e in audio.ALLOWED_EXTENSIONS),
        "presets": {k: v for k, v in PRESETS.items()},
        "processing": "local",
    }


# ----------------------------------------------------------------------------- projects


def _rate_check(ip: str):
    if settings.uploads_per_hour <= 0:
        return
    q = _rate[ip]
    now = time.time()
    while q and q[0] < now - 3600:
        q.popleft()
    if len(q) >= settings.uploads_per_hour:
        raise HTTPException(429, "Upload limit reached. Please try again later.")
    q.append(now)


async def _read_script(script_text: str | None, script_file: UploadFile | None) -> tuple[str, str]:
    if script_file is not None and script_file.filename:
        ext = Path(script_file.filename).suffix.lower()
        if ext not in SCRIPT_EXTS:
            raise HTTPException(415, "Scripts must be .txt, .md, .srt or .vtt files (or pasted text).")
        data = await script_file.read(MAX_SCRIPT_BYTES + 1)
        if len(data) > MAX_SCRIPT_BYTES:
            raise HTTPException(413, "Script file is too large.")
        try:
            return data.decode("utf-8-sig"), storage.safe_display_name(script_file.filename)
        except UnicodeDecodeError:
            return data.decode("latin-1"), storage.safe_display_name(script_file.filename)
    return (script_text or "")[:MAX_SCRIPT_BYTES], "pasted.txt"


@app.post("/api/projects")
async def create_project(request: Request, file: UploadFile = File(...), script_text: str | None = Form(None),
                         script_file: UploadFile | None = File(None), preset: str = Form("youtube")):
    _rate_check(request.client.host if request.client else "?")
    cl = request.headers.get("content-length")
    if cl and cl.isdigit() and int(cl) > settings.max_upload_bytes + 3 * 1024 * 1024:
        raise HTTPException(413, f"File is larger than the {settings.max_upload_mb} MB limit.")
    name = storage.safe_display_name(file.filename)
    ext = Path(name).suffix.lower()
    if ext not in audio.ALLOWED_EXTENSIONS:
        raise HTTPException(415, f"Unsupported file type '{ext or 'none'}'. Upload WAV, MP3, M4A, FLAC, OGG, OPUS or WEBM.")
    pid = storage.new_project_id()
    d = storage.create_project_dir(pid)
    stored = d / f"original{ext}"
    size = 0
    try:
        with open(stored, "wb") as f:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > settings.max_upload_bytes:
                    raise HTTPException(413, f"File is larger than the {settings.max_upload_mb} MB limit.")
                f.write(chunk)
        if size == 0:
            raise HTTPException(422, "The uploaded file is empty.")
        pr = await run_in_threadpool(audio.probe, stored)  # rejects corrupted / non-audio files right away
        script, script_name = await _read_script(script_text, script_file)
        if script.strip():
            (d / "script.txt").write_text(script)
        storage.write_json(d / "project.json", {
            "id": pid, "name": name, "stored_name": stored.name, "size": size, "created_at": time.time(),
            "preset": preset if preset in PRESETS else "youtube", "script_name": script_name if script.strip() else None,
            "duration": pr.duration, "channels": pr.channels,
        })
    except Exception:
        storage.delete_project(pid)
        raise
    pipeline.submit(pid)
    return {"id": pid}


def _project(pid: str) -> tuple[Path, dict]:
    d = storage.project_dir(pid)
    return d, storage.read_json(d / "project.json", {}) or {}


@app.get("/api/projects/{pid}")
def get_project(pid: str):
    d, meta = _project(pid)
    job = storage.read_json(d / "job.json", {}) or {}
    return {"project": {k: v for k, v in meta.items() if k != "stored_name"}, "job": job,
            "has_script": (d / "script.txt").exists()}


@app.post("/api/projects/{pid}/cancel")
def cancel_project(pid: str):
    storage.project_dir(pid)
    return {"cancelled": pipeline.cancel(pid)}


@app.delete("/api/projects/{pid}")
def delete_project(pid: str):
    pipeline.cancel(pid)
    storage.delete_project(pid)
    return {"deleted": True}


@app.get("/api/projects/{pid}/analysis")
def get_analysis(pid: str):
    d, _ = _project(pid)
    a = storage.read_json(d / "analysis.json")
    if a is None:
        raise HTTPException(409, "Analysis is not ready yet.")
    return a


@app.get("/api/projects/{pid}/peaks")
def get_peaks(pid: str):
    d, _ = _project(pid)
    p = storage.read_json(d / "peaks.json")
    if p is None:
        raise HTTPException(409, "Waveform is not ready yet.")
    return p


@app.get("/api/projects/{pid}/audio/preview")
def get_preview(pid: str):
    d, _ = _project(pid)
    f = d / "preview.wav"
    if not f.exists():
        raise HTTPException(409, "Audio preview is not ready yet.")
    return FileResponse(f, media_type="audio/wav")


class EditState(BaseModel):
    edits: dict[str, dict[str, Any]] = Field(default_factory=dict)
    takes: dict[str, int] = Field(default_factory=dict)
    words: dict[str, str] = Field(default_factory=dict)
    gaps: dict[str, str] = Field(default_factory=dict)
    bypass: bool = False


class TimelineReq(BaseModel):
    preset: str = "youtube"
    settings: dict[str, Any] = Field(default_factory=dict)
    state: EditState = Field(default_factory=EditState)


def _timeline(d: Path, req: TimelineReq) -> tuple[dict, dict]:
    a = storage.read_json(d / "analysis.json")
    if a is None:
        raise HTTPException(409, "Analysis is not ready yet.")
    env = np.load(d / "env.npy") if (d / "env.npy").exists() else None
    s = resolve_settings(req.preset, req.settings)
    return a, build_timeline(a, s, req.state.model_dump(), env)


@app.post("/api/projects/{pid}/timeline")
def timeline(pid: str, req: TimelineReq):
    d, _ = _project(pid)
    _, t = _timeline(d, req)
    return t


@app.get("/api/projects/{pid}/state")
def get_state(pid: str):
    d, meta = _project(pid)
    return storage.read_json(d / "state.json", {"preset": meta.get("preset", "youtube"), "settings": {}, "state": {}})


@app.put("/api/projects/{pid}/state")
def put_state(pid: str, req: TimelineReq):
    d, meta = _project(pid)
    storage.write_json(d / "state.json", req.model_dump())
    if req.preset in PRESETS and meta.get("preset") != req.preset:
        meta["preset"] = req.preset
        storage.write_json(d / "project.json", meta)
    return {"saved": True}


@app.post("/api/projects/{pid}/script")
async def set_script(pid: str, script_text: str | None = Form(None), script_file: UploadFile | None = File(None)):
    d, meta = _project(pid)
    if not (d / "transcript.raw.json").exists():
        raise HTTPException(409, "Wait for transcription to finish before adding a script.")
    script, script_name = await _read_script(script_text, script_file)
    if script.strip():
        (d / "script.txt").write_text(script)
        meta["script_name"] = script_name
    else:
        (d / "script.txt").unlink(missing_ok=True)
        meta["script_name"] = None
    storage.write_json(d / "project.json", meta)
    return await run_in_threadpool(pipeline.reanalyze_with_script, d)


class ExportReq(TimelineReq):
    format: str = "mp3"
    bitrate: int = 192
    sample_rate: int = 48000
    bit_depth: int = 16
    normalize: bool = False
    denoise: bool = False
    highpass: bool = False


def _export_basename(meta: dict) -> str:
    stem = Path(meta.get("name") or "voiceover").stem
    stem = re.sub(r"[^A-Za-z0-9 ._\-]+", "", stem).strip() or "voiceover"
    return f"{stem[:80]} - FinalTake"


@app.post("/api/projects/{pid}/export")
async def export(pid: str, req: ExportReq):
    d, meta = _project(pid)
    a, t = _timeline(d, req)
    base = _export_basename(meta)
    out_dir = d / "exports"
    out_dir.mkdir(exist_ok=True)
    fmt = req.format
    if fmt in render.FORMATS:
        if not t["segments"]:
            raise HTTPException(422, "Nothing to export: every part of the recording is removed.")
        raw = out_dir / "render.f32"
        out = out_dir / f"{base}.{render.FORMATS[fmt]['ext']}"

        def work():
            info = render.render_raw(d, a["channels"], t["segments"], raw)
            render.encode(raw, a["channels"], out, fmt, bitrate=req.bitrate, sample_rate=req.sample_rate,
                          normalize=req.normalize, denoise=req.denoise, highpass=req.highpass, peak=info["peak"],
                          bit_depth=req.bit_depth)
            raw.unlink(missing_ok=True)
            return info

        info = await run_in_threadpool(work)
        dur = audio.probe(out).duration
        return {"file": out.name, "url": f"/api/projects/{pid}/exports/{out.name}", "duration": round(dur, 3),
                "expected_duration": t["edited_duration"], "rendered_duration": round(info["duration"], 3)}
    if fmt == "srt":
        content, ext = exports.to_srt(a, t), "srt"
    elif fmt == "txt":
        content, ext = exports.to_text(a, t), "txt"
    elif fmt == "json":
        import json
        content, ext = json.dumps(exports.to_edl(a, t, meta), indent=1, ensure_ascii=False), "json"
    else:
        raise HTTPException(400, "Unknown export format.")
    out = out_dir / f"{base}.{ext}"
    out.write_text(content, encoding="utf-8")
    return {"file": out.name, "url": f"/api/projects/{pid}/exports/{out.name}"}


@app.get("/api/projects/{pid}/exports/{name}")
def download(pid: str, name: str):
    d, _ = _project(pid)
    if not _EXPORT_NAME.match(name) or "/" in name or ".." in name:
        raise HTTPException(400, "Bad file name.")
    f = (d / "exports" / name).resolve()
    if f.parent != (d / "exports").resolve() or not f.is_file():
        raise HTTPException(404, "Export not found.")
    return FileResponse(f, filename=name)


@app.get("/api/privacy", response_class=PlainTextResponse)
def privacy():
    return (f"Audio is processed on this server only. Speech recognition runs locally ({settings.engine}). "
            f"Nothing is sent to external AI providers or used for training. Projects are deleted after "
            f"{settings.retention_hours} hours, or immediately when you delete them.")


if settings.static_dir and Path(settings.static_dir).is_dir():
    _static = Path(settings.static_dir)
    app.mount("/assets", StaticFiles(directory=_static / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = (_static / path).resolve()
        if path and f.is_file() and _static.resolve() in f.parents:
            return FileResponse(f)
        return FileResponse(_static / "index.html")
