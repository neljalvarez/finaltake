# FinalTake

**Record freely. Keep the best take.**

FinalTake is an automatic voiceover editor for YouTubers, educators, video essayists and narrators. Upload a raw voiceover, and it:

- transcribes it with word-level timestamps,
- finds repeated attempts at the same line and keeps your **last complete take** (or the earlier one, if your last attempt trails off),
- removes false starts, stutters, filler words and recording commentary ("wait, let me say that again"),
- shrinks dead air to natural pauses while keeping breaths and dramatic beats,
- lets you review every decision, pick a different take, or restore anything,
- exports the edited audio (MP3, WAV, M4A) plus SRT subtitles, a transcript and a JSON edit decision list, all timed to the **edited** audio.

It edits your real recording. It never generates, synthesizes or replaces your voice.

---

## Quick start (local)

Requirements: **Python 3.10+**, **Node 20+**, and **FFmpeg** on your `PATH` (`ffmpeg -version` should work).

```bash
# 1. Backend
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn finaltake.api:app --port 8000

# 2. Frontend (new terminal)
cd frontend
npm install
npm run dev        # http://localhost:5173  (proxies /api to :8000)
```

Open http://localhost:5173, drop in a recording, click **Clean My Voiceover**.

**First run:** faster-whisper downloads the speech model the first time you transcribe, from huggingface.co. The default `small.en` model is about 480 MB. After that it works offline. If the download fails (no internet), FinalTake falls back to the bundled offline recognizer and tells you so in the editor.

### Single-process mode

Build the frontend once and let the backend serve it:

```bash
cd frontend && npm run build
cd ../backend && FINALTAKE_STATIC_DIR=../frontend/dist uvicorn finaltake.api:app --port 8000
# open http://localhost:8000
```

## Configuration

All optional, via environment variables:

| Variable | Default | Meaning |
|---|---|---|
| `FINALTAKE_DATA_DIR` | `~/.finaltake/data` | Where projects are stored. Never inside the repo. |
| `FINALTAKE_ENGINE` | `auto` | `auto` (Whisper, falling back to pocketsphinx), `faster-whisper`, or `pocketsphinx` |
| `FINALTAKE_WHISPER_MODEL` | `small.en` | Any faster-whisper model: `base.en` is faster, `medium.en` / `large-v3` are more accurate |
| `FINALTAKE_WHISPER_DEVICE` | `auto` | `cpu` or `cuda` |
| `FINALTAKE_WHISPER_COMPUTE_TYPE` | `default` | e.g. `int8` on CPU, `float16` on GPU |
| `FINALTAKE_LANGUAGE` | `en` | `auto` enables language detection (use a multilingual model such as `small`) |
| `FINALTAKE_MAX_UPLOAD_MB` | `500` | Upload size limit |
| `FINALTAKE_MAX_DURATION_S` | `10800` | Longest recording accepted (3 h) |
| `FINALTAKE_RETENTION_HOURS` | `72` | Projects are deleted automatically after this (0 = keep) |
| `FINALTAKE_UPLOADS_PER_HOUR` | `0` | Per-IP upload rate limit for public deployments (0 = off) |
| `FINALTAKE_MAX_JOBS` | `1` | Concurrent processing jobs |
| `FINALTAKE_CORS_ORIGINS` | localhost:5173 | Comma-separated origins allowed to call the API |
| `FINALTAKE_STATIC_DIR` | unset | Serve the built frontend from this folder |

## How it works

```
upload ─▶ ingest ─▶ VAD ─▶ transcription ─▶ retake / mistake detection ─▶ pacing ─▶ edit decision list ─▶ render / export
          (ffprobe   (adaptive  (faster-whisper,    (+ optional script          (presets)   (non-destructive)    (FFmpeg)
           validate)  energy)    pocketsphinx)        alignment)
```

| Module | File |
|---|---|
| Audio ingestion, validation, waveform peaks | `backend/finaltake/audio.py` |
| Speech detection (adaptive VAD, word-edge refinement, breath detection) | `backend/finaltake/vad.py` |
| Transcription engines | `backend/finaltake/transcribe.py` |
| Retake, false-start, stutter, filler, cue detection | `backend/finaltake/engine/detect.py` |
| Script parsing, alignment, coverage report | `backend/finaltake/engine/script.py` |
| Pacing presets and edit decision list / timeline | `backend/finaltake/engine/timeline.py` |
| Audio rendering (crossfades, clipping guard, encoding) | `backend/finaltake/render.py` |
| SRT / TXT / JSON exports | `backend/finaltake/exports.py` |
| Job runner and processing stages | `backend/finaltake/pipeline.py` |
| HTTP API | `backend/finaltake/api.py` |
| Web app (landing, processing, editor) | `frontend/src` |

### Retake detection

Retakes are found locally, never by comparing every sentence with every other one:

1. **Anchored restart.** A later point in the recording starts with the same two words as an earlier one, or with a swapped first word at sentence starts ("*The* computer is…" → "*Your* computer is…"), within about 75 seconds.
2. **Prefix alignment.** The earlier attempt must be an approximate *prefix* of the later one. A semi-global token alignment with fuzzy word matching tolerates small transcription differences, cut-off words ("transis—" vs "transistor"), and extra words added in the retake.
3. **Completeness.** Was the earlier attempt cut off (dash, ellipsis, pause without a sentence end)? Is the *last* attempt itself cut off and shorter? If so, the earlier complete take wins.
4. **Correction cues.** Strong cues ("let me say that again", "take two", "scratch that") count anywhere. Weak ones ("wait", "sorry") count only when spoken on their own.
5. **Safeguards** that lower confidence or veto a match:
   - The earlier version contains content words the later one doesn't. "The sensor measures temperature. The sensor measures humidity." is two ideas.
   - A complete sentence that started mid-sentence. "Remember the transistor? The transistor is…" is a callback.
   - Rhetorical patterns ("bigger and bigger", "step by step") and intensifiers ("really, really").
   - Attempts that match *different* lines of your script.
   - Low transcription confidence, and unpunctuated transcripts.

Every proposal gets a **confidence** and a plain-English **reason**. Proposals above the sensitivity threshold (cautious 0.80, balanced 0.72, thorough 0.62) are applied automatically. Proposals between 0.45 and the threshold are marked **Needs review** and left in.

### Pacing

Gaps are classified as inside a sentence, after a clause, between sentences, between paragraphs, or dramatic (after a question or ellipsis, or before a very short punchy sentence). Each class is shortened to the preset's target and never lengthened:

| Preset | In sentence | Between sentences | Between paragraphs | Dramatic up to |
|---|---|---|---|---|
| Natural | 0.26 s | 0.50 s | 0.85 s | 1.3 s |
| YouTube (default) | 0.18 s | 0.36 s | 0.62 s | 0.85 s |
| Fast-paced | 0.11 s | 0.24 s | 0.42 s | 0.5 s |

Cut points snap to the quietest 10 ms frame nearby. Word edges are extended outward to the true speech boundary so consonants aren't clipped, cuts never come within 12 ms of a removed word, and every join gets a short equal-power crossfade. Playback speed is never changed.

### Non-destructive editing

The original upload is never modified. The edit is a function of `(analysis, preset, your decisions)`. Both the browser preview and the export use the same server-side timeline function, so what you hear is what you export. Your decisions autosave, and undo/redo covers every change.

## Testing

```bash
cd backend
pip install -r requirements-dev.txt
pytest -q
```

There are 53 tests. They cover the spec's cases: three consecutive attempts, an incomplete final attempt, repeated words, rephrased attempts, paragraph restarts, intentional repetition, similar sentences with different ideas, long silences, short natural pauses, noisy and quiet recordings, recording commentary, script-guided editing, missing script sections, audio with no mistakes, empty/invalid/corrupted files, cancellation, and subtitle sync. Two properties are checked against the rendered audio:

- **Cut accuracy:** every kept word is located in the exported audio by cross-correlation and must be intact (correlation > 0.995) and within 3 ms of where the timeline says it is.
- **False positives:** a 288-word clean narration with repeated technical terms must lose **zero** words at every sensitivity. The rate is printed with `pytest -s`.

Test audio is synthesized word by word with eSpeak NG (`espeakng-loader`), so ground-truth word timings are known. This tests everything after transcription on real audio. `tests/test_api.py` runs the full HTTP flow (upload → 7 processing stages → timeline → all six export formats → delete) with the real offline recognizer.

Developer tools:

- `python scripts/build_demo.py` rebuilds the landing-page before/after demo with the real engine.
- `python scripts/dev_fixture_project.py` creates an editor project from a ground-truth transcript, which helps with UI work without a speech model.

## Deployment

FinalTake needs a **long-running Python process with FFmpeg and enough CPU/RAM for Whisper**. Serverless platforms (Vercel functions, Netlify functions, Cloudflare Workers) **cannot** run the backend: transcription takes minutes, needs ~1–2 GB RAM, and writes large temporary files.

Options:

- **Your own machine.** The best fit for creators. Free, private, and fast with a GPU.
- **A VPS or container host** (Hetzner, DigitalOcean, Fly.io machines, Railway, Render background services). Use the included `Dockerfile` with a persistent volume for `/data` and `/models`. Rough sizing with `small.en` on CPU: 2 vCPU / 4 GB RAM transcribes at roughly 0.3–1× real time. A 10-minute voiceover takes about 3–10 minutes. `base.en` is ~2× faster and less accurate.
- **Split hosting:** the frontend can go on Vercel/Netlify as a static site (`npm run build` → `frontend/dist`) if `/api` is proxied to the backend host. Set `FINALTAKE_CORS_ORIGINS` accordingly.

```bash
docker build -t finaltake .
docker run -p 8000:8000 -v finaltake-data:/data -v finaltake-models:/models finaltake
```

For public deployments, put it behind a reverse proxy with HTTPS and a request body limit, set `FINALTAKE_UPLOADS_PER_HOUR`, and keep `FINALTAKE_MAX_JOBS` low.

## Privacy and security

- All processing happens on the server you run. Audio is never sent to an external AI provider, and nothing is used for training.
- Projects live in `FINALTAKE_DATA_DIR`, are deleted after `FINALTAKE_RETENTION_HOURS`, and can be deleted immediately from the editor.
- Uploads are stored under random IDs. User filenames are only display metadata. Files are validated with ffprobe against an allowlist of containers. FFmpeg runs with argument lists (no shell) and a `file`-only protocol whitelist. Export downloads are restricted to the project's export folder.
- `.gitignore` excludes audio files, data directories and `.env` files.

## Known limitations

- **Not verified with Whisper in the development sandbox.** The build environment could not reach huggingface.co, so the faster-whisper path is implemented to the library's API but has not been run end to end there. Everything after transcription was tested on real audio, and the full HTTP flow was tested with pocketsphinx. Please try a real recording with Whisper first.
- **Whisper may tidy up disfluencies.** Whisper sometimes drops "um"s or merges a restart into one clean sentence, and FinalTake can only cut what is in the transcript. It uses a verbatim-style prompt and `condition_on_previous_text=False` to reduce this. Untranscribed sounds in long gaps are still removed by pause shortening.
- **The fallback recognizer (pocketsphinx) is far less accurate** and unpunctuated. FinalTake detects more cautiously with it. Use Whisper for real work.
- **Semantic similarity** (embedding models) isn't used yet. Heavily reworded retakes are caught only when you provide a script, or when they share an opening and most words.
- **Preview vs export.** Browser preview skips removed audio in real time, so jumps can sound slightly abrupt. Exports are rendered on the server with crossfades.
- **Very long recordings:** the editor loads the full transcript and a 24 kHz preview WAV, which is fine for typical voiceovers (up to about an hour).
- **English first.** Detection rules (cues, fillers, stopwords) are English. Other languages transcribe, but retake detection is less reliable.
- **Docker image not built in the development sandbox** (no Docker daemon was available). The Dockerfile is straightforward but untested.
- Script import supports plain text, Markdown, SRT and VTT. DOCX/PDF aren't supported yet.

## License

No license has been chosen yet. Third-party components: faster-whisper (MIT), pocketsphinx (BSD-2), FFmpeg (LGPL/GPL depending on build, invoked as an external program), wavesurfer.js (BSD-3), React (MIT), Schibsted Grotesk (OFL). eSpeak NG (GPL-3) is used only to generate test fixtures and the demo audio, and is not shipped in the application.
