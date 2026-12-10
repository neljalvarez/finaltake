import { useEffect, useRef, useState } from "react";
import { Button, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { fmt } from "../lib/time";
import type { Doc } from "./useEditor";

const FORMATS = [
  { id: "mp3", label: "MP3", note: "Edited voiceover" },
  { id: "wav", label: "WAV", note: "Lossless, for your video editor" },
  { id: "m4a", label: "M4A", note: "AAC audio" },
  { id: "srt", label: "SRT", note: "Subtitles timed to the edit" },
  { id: "txt", label: "TXT", note: "Final transcript" },
  { id: "json", label: "JSON", note: "Edit decision list" },
] as const;

type Fmt = (typeof FORMATS)[number]["id"];

export default function ExportDialog({ id, doc, editedDuration, onClose }: { id: string; doc: Doc; editedDuration: number; onClose: () => void }) {
  const [fmtId, setFmt] = useState<Fmt>("mp3");
  const [bitrate, setBitrate] = useState(192);
  const [sampleRate, setSampleRate] = useState(48000);
  const [bitDepth, setBitDepth] = useState(16);
  const [normalize, setNormalize] = useState(false);
  const [highpass, setHighpass] = useState(false);
  const [denoise, setDenoise] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ file: string; url: string; duration?: number } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const isAudio = fmtId === "mp3" || fmtId === "wav" || fmtId === "m4a";

  useEffect(() => {
    dialog.current?.showModal();
  }, []);

  const go = async () => {
    setBusy(true);
    setErr(null);
    setResult(null);
    try {
      const r = await api.export(id, {
        preset: doc.preset,
        settings: doc.settings,
        state: doc.state,
        format: fmtId,
        bitrate,
        sample_rate: sampleRate,
        bit_depth: bitDepth,
        normalize,
        highpass,
        denoise,
      });
      setResult(r);
      const a = document.createElement("a");
      a.href = r.url;
      a.download = r.file;
      document.body.appendChild(a);
      a.click();
      a.remove();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <dialog
      ref={dialog}
      onClose={onClose}
      onClick={(e) => e.target === dialog.current && dialog.current?.close()}
      className="m-auto w-[min(520px,calc(100vw-2rem))] rounded-xl border border-line bg-surface p-0 text-ink shadow-2xl backdrop:bg-black/40"
    >
      <div className="p-5">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-semibold tracking-tight">Export</h2>
          <button onClick={() => dialog.current?.close()} className="grid size-8 place-items-center rounded-md text-muted hover:bg-sunken hover:text-ink" aria-label="Close">
            <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden><path d="M2 2l10 10M12 2L2 12" stroke="currentColor" strokeWidth="1.6" /></svg>
          </button>
        </div>
        <p className="mt-1 text-sm text-muted">
          Uses your current edit. Edited length <span className="tnum">{fmt(editedDuration)}</span>.
        </p>

        <div className="mt-4 grid grid-cols-3 gap-1.5" role="radiogroup" aria-label="Format">
          {FORMATS.map((f) => (
            <label
              key={f.id}
              className={`cursor-pointer rounded-lg border px-3 py-2 has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-accent ${fmtId === f.id ? "border-accent bg-accent-soft" : "border-line hover:border-line-strong"}`}
            >
              <input type="radio" name="fmt" className="sr-only" checked={fmtId === f.id} onChange={() => setFmt(f.id)} />
              <span className="block text-sm font-semibold">{f.label}</span>
              <span className="block text-[12px] leading-tight text-muted">{f.note}</span>
            </label>
          ))}
        </div>

        {isAudio && (
          <div className="mt-5 space-y-3 text-sm">
            <div className="grid grid-cols-2 gap-3">
              {fmtId !== "wav" ? (
                <label className="block text-ink-2">
                  Bitrate
                  <select value={bitrate} onChange={(e) => setBitrate(Number(e.target.value))} className="mt-1 block w-full rounded-md border border-line-strong bg-surface px-2 py-1.5 text-ink">
                    {[128, 192, 256, 320].map((b) => (
                      <option key={b} value={b}>{b} kbps</option>
                    ))}
                  </select>
                </label>
              ) : (
                <label className="block text-ink-2">
                  Bit depth
                  <select value={bitDepth} onChange={(e) => setBitDepth(Number(e.target.value))} className="mt-1 block w-full rounded-md border border-line-strong bg-surface px-2 py-1.5 text-ink">
                    <option value={16}>16-bit</option>
                    <option value={24}>24-bit</option>
                  </select>
                </label>
              )}
              <label className="block text-ink-2">
                Sample rate
                <select value={sampleRate} onChange={(e) => setSampleRate(Number(e.target.value))} className="mt-1 block w-full rounded-md border border-line-strong bg-surface px-2 py-1.5 text-ink">
                  <option value={48000}>48 kHz (video)</option>
                  <option value={44100}>44.1 kHz</option>
                </select>
              </label>
            </div>
            <fieldset className="space-y-1.5">
              <legend className="mb-1 text-ink-2">Optional processing</legend>
              {[
                [normalize, setNormalize, "Normalize loudness to −16 LUFS (YouTube-friendly)"],
                [highpass, setHighpass, "High-pass filter (removes rumble below 80 Hz)"],
                [denoise, setDenoise, "Gentle background noise reduction"],
              ].map(([v, set, label]) => (
                <label key={label as string} className="flex items-center gap-2 text-ink-2">
                  <input type="checkbox" className="accent-[var(--accent)]" checked={v as boolean} onChange={(e) => (set as (b: boolean) => void)(e.target.checked)} />
                  {label as string}
                </label>
              ))}
              <p className="text-[12px] text-muted">Off by default so your voice is left exactly as recorded.</p>
            </fieldset>
          </div>
        )}

        {err && <p role="alert" className="mt-4 rounded-md bg-cut-soft px-3 py-2 text-sm text-cut">{err}</p>}
        {result && (
          <p className="mt-4 rounded-md bg-accent-soft px-3 py-2 text-sm text-ink" role="status">
            Exported <a className="font-medium underline" href={result.url} download={result.file}>{result.file}</a>
            {result.duration ? <span className="tnum text-muted"> ({fmt(result.duration)})</span> : null}. If the download didn't start, click the file name.
          </p>
        )}
      </div>
      <div className="flex justify-end gap-2 border-t border-line px-5 py-3">
        <Button variant="ghost" onClick={() => dialog.current?.close()}>Close</Button>
        <Button variant="primary" onClick={go} disabled={busy}>
          {busy ? <><Spinner size={14} /> {isAudio ? "Rendering" : "Exporting"}</> : `Export ${FORMATS.find((f) => f.id === fmtId)!.label}`}
        </Button>
      </div>
    </dialog>
  );
}
