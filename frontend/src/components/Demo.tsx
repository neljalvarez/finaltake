import { useEffect, useMemo, useRef, useState } from "react";
import { fmt } from "../lib/time";

type DemoWord = { text: string; start: number; end: number; removed: boolean; category: string | null; out_start: number | null };
type DemoData = {
  original_duration: number;
  edited_duration: number;
  peaks_per_second: number;
  peaks: number[];
  segments: { src_start: number; src_end: number }[];
  words: DemoWord[];
  edits: { category: string; reason: string }[];
};

type Region = { start: number; end: number; kept: boolean; bars: number[] };

const BARS_PER_SECOND = 8;

/** Before/after demo built from a real FinalTake edit (see scripts/build_demo.py). */
export default function Demo() {
  const [data, setData] = useState<DemoData | null>(null);
  const [view, setView] = useState<"original" | "cleaned">("original");
  const [playing, setPlaying] = useState(false);
  const [t, setT] = useState(0);
  const audio = useRef<HTMLAudioElement>(null);
  const root = useRef<HTMLDivElement>(null);
  const revealed = useRef(false);

  useEffect(() => {
    fetch("/demo/demo.json")
      .then((r) => (r.ok ? r.json() : null))
      .then(setData)
      .catch(() => setData(null));
  }, []);

  // The one orchestrated moment on the page: when the demo scrolls into view, the edit is applied.
  useEffect(() => {
    if (!data || !root.current) return;
    const io = new IntersectionObserver(
      (es) => {
        if (es.some((e) => e.isIntersecting) && !revealed.current) {
          revealed.current = true;
          setTimeout(() => setView("cleaned"), 900);
        }
      },
      { threshold: 0.5 },
    );
    io.observe(root.current);
    return () => io.disconnect();
  }, [data]);

  const regions = useMemo<Region[]>(() => {
    if (!data) return [];
    const out: Region[] = [];
    let prev = 0;
    const bars = (a: number, b: number) => {
      const res: number[] = [];
      const step = 1 / BARS_PER_SECOND;
      for (let x = a; x < b - 1e-6; x += step) {
        const i0 = Math.floor(x * data.peaks_per_second);
        const i1 = Math.max(i0 + 1, Math.floor(Math.min(b, x + step) * data.peaks_per_second));
        let m = 0;
        for (let i = i0; i < i1 && i < data.peaks.length; i++) m = Math.max(m, data.peaks[i]);
        res.push(m);
      }
      return res;
    };
    for (const s of data.segments) {
      if (s.src_start - prev > 0.05) out.push({ start: prev, end: s.src_start, kept: false, bars: bars(prev, s.src_start) });
      out.push({ start: s.src_start, end: s.src_end, kept: true, bars: bars(s.src_start, s.src_end) });
      prev = s.src_end;
    }
    if (data.original_duration - prev > 0.05)
      out.push({ start: prev, end: data.original_duration, kept: false, bars: bars(prev, data.original_duration) });
    return out;
  }, [data]);

  const src = view === "original" ? "/demo/original.mp3" : "/demo/cleaned.mp3";

  useEffect(() => {
    const a = audio.current;
    if (!a) return;
    a.pause();
    setPlaying(false);
    setT(0);
  }, [view]);

  useEffect(() => {
    let raf = 0;
    const tick = () => {
      if (audio.current) setT(audio.current.currentTime);
      raf = requestAnimationFrame(tick);
    };
    if (playing) raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing]);

  if (!data) return null;

  const cleaned = view === "cleaned";
  const counts: Record<string, number> = {};
  for (const e of data.edits) counts[e.category] = (counts[e.category] || 0) + 1;
  const saved = data.original_duration - data.edited_duration;
  const current = (w: DemoWord) =>
    playing && (cleaned ? w.out_start !== null && !w.removed && t >= w.out_start && t < w.out_start + (w.end - w.start) : t >= w.start && t < w.end);

  const toggle = () => {
    const a = audio.current;
    if (!a) return;
    if (a.paused) {
      a.play().then(() => setPlaying(true)).catch(() => setPlaying(false));
    } else {
      a.pause();
      setPlaying(false);
    }
  };

  return (
    <div ref={root} className="rounded-xl border border-line bg-surface">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-3">
        <div role="tablist" aria-label="Demo version" className="inline-flex rounded-md bg-sunken p-0.5 text-sm">
          {(["original", "cleaned"] as const).map((v) => (
            <button
              key={v}
              role="tab"
              aria-selected={view === v}
              onClick={() => {
                revealed.current = true;
                setView(v);
              }}
              className={`rounded px-3 py-1 font-medium ${view === v ? "bg-surface text-ink shadow-[0_0_0_1px_var(--line)]" : "text-muted hover:text-ink"}`}
            >
              {v === "original" ? "Raw recording" : "FinalTake edit"}
              <span className="tnum ml-2 text-muted">{fmt(v === "original" ? data.original_duration : data.edited_duration)}</span>
            </button>
          ))}
        </div>
        <button
          onClick={toggle}
          className="inline-flex h-8 items-center gap-2 rounded-md bg-ink px-3 text-sm font-medium text-bg hover:opacity-90"
          aria-label={playing ? "Pause demo" : "Play demo"}
        >
          {playing ? (
            <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden><rect x="2" y="1" width="3" height="10" fill="currentColor" /><rect x="7" y="1" width="3" height="10" fill="currentColor" /></svg>
          ) : (
            <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden><path d="M2 1l9 5-9 5z" fill="currentColor" /></svg>
          )}
          {playing ? "Pause" : `Play ${cleaned ? "edit" : "raw take"}`}
        </button>
        <audio ref={audio} src={src} preload="none" onEnded={() => setPlaying(false)} />
      </div>

      <p className="px-5 pt-5 text-[17px] leading-[1.75] text-ink sm:text-[19px]" aria-live="off">
        {data.words.map((w, i) => {
          const cut = cleaned && w.removed;
          return (
            <span key={i}>
              <span
                className={`rounded-[3px] transition-[color,text-decoration-color,opacity] duration-500 ${current(w) ? "bg-accent-soft" : ""}`}
                style={{
                  transitionDelay: cleaned ? `${i * 18}ms` : "0ms",
                  color: cut ? (w.category === "filler_words" ? "var(--muted)" : "var(--cut)") : undefined,
                  textDecorationLine: "line-through",
                  textDecorationThickness: "1.5px",
                  textDecorationColor: cut ? "currentColor" : "transparent",
                  opacity: cut && w.category === "filler_words" ? 0.7 : 1,
                }}
              >
                {w.text}
              </span>{" "}
            </span>
          );
        })}
      </p>

      <div className="px-5 pt-5 pb-2" aria-hidden>
        <div className="flex h-16 items-center gap-[2px]">
          {regions.map((r, i) => (
            <div
              key={i}
              className="flex h-full items-center overflow-hidden transition-[flex-grow] duration-700 ease-in-out"
              style={{ flexGrow: cleaned && !r.kept ? 0.0001 : r.end - r.start, flexBasis: 0, transitionDelay: cleaned ? "350ms" : "0ms" }}
            >
              <div
                className="flex h-full w-full items-center transition-opacity duration-500"
                style={{ gap: cleaned && !r.kept ? 0 : 2, opacity: cleaned && !r.kept ? 0 : 1, transitionDelay: cleaned ? "350ms" : "0ms" }}
              >
                {r.bars.map((b, j) => (
                  <span
                    key={j}
                    className="max-w-[4px] min-w-0 flex-1 rounded-full transition-colors duration-500"
                    style={{
                      height: `${Math.max(4, b * 100)}%`,
                      background: r.kept ? "var(--ink)" : cleaned ? "var(--cut)" : "var(--wave, #b9c0ca)",
                      opacity: r.kept ? 0.85 : 0.55,
                    }}
                  />
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="flex flex-wrap gap-x-6 gap-y-1 border-t border-line px-5 py-3 text-sm text-muted">
        <span className="tnum">
          <span className="font-medium text-ink">{saved.toFixed(1)}s</span> removed of {data.original_duration.toFixed(1)}s
        </span>
        {counts.repeated_takes || counts.false_starts ? (
          <span>{(counts.repeated_takes || 0) + (counts.false_starts || 0)} restarted lines, keeping the last good take</span>
        ) : null}
        {counts.filler_words ? <span>{counts.filler_words} filler words</span> : null}
        <span>Long pauses tightened</span>
      </div>
      <p className="px-5 pb-4 text-xs text-muted">
        Sample read by a synthetic voice so we can ship it with the site. The edit itself was made by FinalTake's engine.
      </p>
    </div>
  );
}
