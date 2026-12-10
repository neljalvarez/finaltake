import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import Demo from "../components/Demo";
import { Button, Logo, Spinner, ThemeToggle } from "../components/ui";
import { api, recent, upload, type Health, type Preset, type Recent } from "../lib/api";
import { fmt } from "../lib/time";

const PRESETS: { id: Preset; label: string; hint: string }[] = [
  { id: "natural", label: "Natural", hint: "Keeps breaths and comfortable pauses. Removes only clear mistakes." },
  { id: "youtube", label: "YouTube", hint: "Removes retakes and dead air. Tight, energetic, still human." },
  { id: "fast", label: "Fast-paced", hint: "Short pauses for Shorts, Reels and TikTok." },
];

const ACCEPT = ".wav,.mp3,.m4a,.aac,.flac,.ogg,.oga,.opus,.webm,.mp4,.mov,.aif,.aiff,.caf";

function UploadPanel({ health }: { health: Health | null }) {
  const nav = useNavigate();
  const [file, setFile] = useState<File | null>(null);
  const [duration, setDuration] = useState<number | null>(null);
  const [preset, setPreset] = useState<Preset>("youtube");
  const [showScript, setShowScript] = useState(false);
  const [scriptText, setScriptText] = useState("");
  const [scriptFile, setScriptFile] = useState<File | null>(null);
  const [drag, setDrag] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const abort = useRef<(() => void) | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const maxMb = health?.limits.max_upload_mb ?? 500;

  const choose = (f: File | undefined | null) => {
    setError(null);
    setDuration(null);
    if (!f) return;
    const ext = "." + (f.name.split(".").pop() || "").toLowerCase();
    if (!ACCEPT.split(",").includes(ext)) {
      setError(`${f.name} isn't a supported audio file. Use WAV, MP3, M4A, FLAC, OGG, OPUS or WEBM.`);
      return;
    }
    if (f.size > maxMb * 1024 * 1024) {
      setError(`${f.name} is ${(f.size / 1048576).toFixed(0)} MB. The limit is ${maxMb} MB.`);
      return;
    }
    setFile(f);
    const url = URL.createObjectURL(f);
    const a = new Audio();
    a.preload = "metadata";
    a.onloadedmetadata = () => {
      if (isFinite(a.duration)) setDuration(a.duration);
      URL.revokeObjectURL(url);
    };
    a.onerror = () => URL.revokeObjectURL(url);
    a.src = url;
  };

  const start = async () => {
    if (!file) {
      input.current?.click();
      return;
    }
    setError(null);
    setProgress(0);
    const u = upload(file, { preset, scriptText: showScript ? scriptText : "", scriptFile: showScript ? scriptFile : null }, setProgress);
    abort.current = u.abort;
    try {
      const { id } = await u.promise;
      recent.add({ id, name: file.name, at: Date.now() });
      nav(`/p/${id}`);
    } catch (e) {
      setError((e as Error).message);
      setProgress(null);
    }
  };

  return (
    <div className="rounded-xl border border-line bg-surface p-5 sm:p-6">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDrag(true);
        }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDrag(false);
          choose(e.dataTransfer.files?.[0]);
        }}
        onClick={() => progress === null && input.current?.click()}
        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && input.current?.click()}
        role="button"
        tabIndex={0}
        aria-label="Choose a voiceover recording"
        className={`flex min-h-36 cursor-pointer flex-col items-center justify-center rounded-lg border-[1.5px] border-dashed px-4 py-6 text-center transition-colors ${
          drag ? "border-accent bg-accent-soft" : "border-line-strong hover:border-ink-2 hover:bg-sunken"
        }`}
      >
        <input ref={input} type="file" accept={ACCEPT} className="hidden" onChange={(e) => choose(e.target.files?.[0])} />
        {file ? (
          <>
            <div className="max-w-full truncate font-medium text-ink">{file.name}</div>
            <div className="tnum mt-1 text-sm text-muted">
              {(file.size / 1048576).toFixed(1)} MB{duration ? `, ${fmt(duration)}` : ""}. Click to choose a different file.
            </div>
          </>
        ) : (
          <>
            <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" className="text-muted" aria-hidden>
              <path d="M12 3v12m0-12l-4 4m4-4l4 4M5 15v3a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-3" />
            </svg>
            <div className="mt-2 font-medium text-ink">Drop your raw voiceover here</div>
            <div className="mt-1 text-sm text-muted">or click to browse. WAV, MP3, M4A, FLAC, OGG, WEBM up to {maxMb} MB.</div>
          </>
        )}
      </div>

      <fieldset className="mt-5">
        <legend className="mb-2 text-sm font-medium text-ink">Editing style</legend>
        <div className="grid grid-cols-3 gap-1 rounded-lg bg-sunken p-1">
          {PRESETS.map((p) => (
            <label
              key={p.id}
              className={`cursor-pointer rounded-md px-2 py-1.5 text-center text-sm font-medium transition-colors has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-accent ${
                preset === p.id ? "bg-surface text-ink shadow-[0_0_0_1px_var(--line)]" : "text-muted hover:text-ink"
              }`}
            >
              <input type="radio" name="preset" value={p.id} checked={preset === p.id} onChange={() => setPreset(p.id)} className="sr-only" />
              {p.label}
            </label>
          ))}
        </div>
        <p className="mt-2 text-sm text-muted">{PRESETS.find((p) => p.id === preset)?.hint}</p>
      </fieldset>

      <div className="mt-4">
        <button
          type="button"
          onClick={() => setShowScript((s) => !s)}
          aria-expanded={showScript}
          className="text-sm font-medium text-ink-2 underline decoration-line-strong underline-offset-4 hover:decoration-ink"
        >
          {showScript ? "Remove script" : "Add your script (optional)"}
        </button>
        {showScript && (
          <div className="mt-3 space-y-2">
            <textarea
              value={scriptText}
              onChange={(e) => setScriptText(e.target.value)}
              disabled={!!scriptFile}
              rows={4}
              placeholder="Paste what you meant to say. FinalTake uses it to find the right take of every line and to spot anything you didn't record."
              className="w-full resize-y rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink placeholder:text-muted disabled:opacity-50"
            />
            <label className="inline-flex cursor-pointer items-center gap-2 text-sm text-muted hover:text-ink">
              <input type="file" accept=".txt,.md,.srt,.vtt" className="sr-only" onChange={(e) => setScriptFile(e.target.files?.[0] ?? null)} />
              <span className="underline underline-offset-4">{scriptFile ? scriptFile.name : "or upload a .txt, .md or .srt file"}</span>
            </label>
            {scriptFile && (
              <button className="ml-3 text-sm text-muted hover:text-ink" onClick={() => setScriptFile(null)}>
                Clear
              </button>
            )}
          </div>
        )}
      </div>

      {error && (
        <p role="alert" className="mt-4 rounded-md bg-cut-soft px-3 py-2 text-sm text-cut">
          {error}
        </p>
      )}

      <div className="mt-5 flex items-center gap-3">
        <Button variant="primary" size="lg" className="flex-1 sm:flex-none" onClick={start} disabled={progress !== null}>
          {progress !== null ? (
            <>
              <Spinner /> Uploading <span className="tnum">{Math.round(progress * 100)}%</span>
            </>
          ) : (
            "Clean My Voiceover"
          )}
        </Button>
        {progress !== null && (
          <Button variant="ghost" onClick={() => abort.current?.()}>
            Cancel
          </Button>
        )}
      </div>
      {health && !health.engines.faster_whisper && health.engines.pocketsphinx && (
        <p className="mt-3 text-xs text-muted">
          This server is using the basic offline recognizer. For accurate transcripts, install faster-whisper on the server.
        </p>
      )}
    </div>
  );
}

function RecentProjects() {
  const [items, setItems] = useState<Recent[]>(() => recent.list());
  if (!items.length) return null;
  return (
    <section className="mx-auto max-w-6xl px-5 pt-16 sm:px-8">
      <h2 className="text-lg font-semibold tracking-tight">Your recent projects</h2>
      <ul className="mt-3 divide-y divide-line rounded-lg border border-line bg-surface">
        {items.map((r) => (
          <li key={r.id} className="flex items-center justify-between gap-3 px-4 py-2.5 text-sm">
            <Link to={`/p/${r.id}`} className="truncate font-medium text-ink hover:underline">
              {r.name}
            </Link>
            <span className="flex shrink-0 items-center gap-3 text-muted">
              {new Date(r.at).toLocaleDateString()}
              <button
                className="hover:text-ink"
                onClick={() => {
                  recent.remove(r.id);
                  setItems(recent.list());
                }}
                aria-label={`Forget ${r.name}`}
              >
                Forget
              </button>
            </span>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-xs text-muted">Stored in this browser only. Projects are deleted from the server automatically after a few days.</p>
    </section>
  );
}

const STEPS = [
  ["Transcribe", "Every word is timestamped against your audio, so cutting text cuts the exact sound."],
  ["Find the retakes", "When you restart a line, FinalTake keeps your last complete attempt. If that last attempt trails off, it keeps the one before."],
  ["Tighten the pacing", "Dead air shrinks to natural pauses. Breaths and dramatic beats stay. Nothing is sped up."],
  ["Review and export", "Every cut shows why it was made. Unsure ones wait for you. Export audio and subtitles timed to the edit."],
];

export default function Landing() {
  const [health, setHealth] = useState<Health | null>(null);
  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth(null));
  }, []);

  return (
    <div className="min-h-full">
      <header className="mx-auto flex max-w-6xl items-center justify-between px-5 py-4 sm:px-8">
        <Logo />
        <nav className="flex items-center gap-1 text-sm">
          <a href="#how" className="rounded-md px-2.5 py-1.5 text-ink-2 hover:bg-sunken hover:text-ink">How it works</a>
          <a href="#privacy" className="rounded-md px-2.5 py-1.5 text-ink-2 hover:bg-sunken hover:text-ink">Privacy</a>
          <ThemeToggle />
        </nav>
      </header>

      <main>
        <section className="mx-auto grid max-w-6xl gap-10 px-5 pt-10 sm:px-8 lg:grid-cols-[1.25fr_1fr] lg:gap-14 lg:pt-16">
          <div className="lg:pt-6">
            <h1 className="text-[44px] leading-[1.02] font-semibold tracking-[-0.035em] text-ink sm:text-[60px] text-balance">
              Your final take.
              <br />
              <span className="text-muted">Without the editing.</span>
            </h1>
            <p className="mt-6 max-w-[34ch] text-lg leading-relaxed text-ink-2">
              Automatically remove mistakes, repeated sentences, and awkward pauses from your voiceovers.
            </p>
            <p className="mt-4 max-w-[46ch] text-[15px] leading-relaxed text-muted">
              Record the way you naturally do, restarts and all. FinalTake edits your real voice and never generates or replaces it.
            </p>
          </div>
          <UploadPanel health={health} />
        </section>

        <section className="mx-auto max-w-6xl px-5 pt-16 sm:px-8 lg:pt-24" aria-labelledby="demo-h">
          <h2 id="demo-h" className="sr-only">
            Before and after
          </h2>
          <Demo />
        </section>

        <RecentProjects />

        <section id="how" className="mx-auto max-w-6xl scroll-mt-8 px-5 pt-20 sm:px-8">
          <h2 className="text-2xl font-semibold tracking-tight">How it works</h2>
          <ol className="mt-6 grid gap-px overflow-hidden rounded-xl border border-line bg-line sm:grid-cols-2 lg:grid-cols-4">
            {STEPS.map(([t, d], i) => (
              <li key={t} className="bg-surface p-5">
                <div className="tnum text-sm text-muted">Step {i + 1}</div>
                <div className="mt-1 font-semibold text-ink">{t}</div>
                <p className="mt-2 text-sm leading-relaxed text-ink-2">{d}</p>
              </li>
            ))}
          </ol>
        </section>

        <section id="privacy" className="mx-auto grid max-w-6xl scroll-mt-8 gap-10 px-5 pt-20 pb-24 sm:px-8 md:grid-cols-2">
          <div>
            <h2 className="text-2xl font-semibold tracking-tight">Your recordings stay private</h2>
            <ul className="mt-4 space-y-2.5 text-[15px] leading-relaxed text-ink-2">
              <li>Speech recognition and editing run on the FinalTake server you're connected to. Audio is never sent to an outside AI service.</li>
              <li>Recordings are never used to train models.</li>
              <li>
                Projects are deleted automatically after {health?.limits.retention_hours ?? 72} hours, or immediately when you choose Delete project in the editor.
              </li>
              <li>Your original file is never modified. Every edit can be undone.</li>
            </ul>
          </div>
          <div>
            <h2 className="text-2xl font-semibold tracking-tight">Supported audio</h2>
            <p className="mt-4 text-[15px] leading-relaxed text-ink-2">
              WAV, MP3, M4A, AAC, FLAC, OGG, OPUS, WEBM, AIFF, and the audio track of MP4 or MOV files. Up to {health?.limits.max_upload_mb ?? 500} MB and{" "}
              {health ? Math.round(health.limits.max_duration_min / 60) : 3} hours per recording.
            </p>
            <p className="mt-3 text-[15px] leading-relaxed text-ink-2">
              Export the edited voiceover as MP3, WAV or M4A, with SRT subtitles, a plain transcript, and a JSON edit decision list. All timed to the edited audio.
            </p>
          </div>
        </section>
      </main>

      <footer className="border-t border-line">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2 px-5 py-6 text-sm text-muted sm:px-8">
          <span>FinalTake. Record freely. Keep the best take.</span>
          <span>English first. Built for narrators, educators and video essayists.</span>
        </div>
      </footer>
    </div>
  );
}
