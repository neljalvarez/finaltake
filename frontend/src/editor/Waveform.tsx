import { useEffect, useRef, useState } from "react";
import WaveSurfer from "wavesurfer.js";
import RegionsPlugin from "wavesurfer.js/dist/plugins/regions.esm.js";
import TimelinePlugin from "wavesurfer.js/dist/plugins/timeline.esm.js";
import type { Analysis, Timeline } from "../lib/api";
import type { Player } from "./player";

type Props = {
  player: Player;
  peaks: { data: number[]; duration: number };
  timeline: Timeline | null;
  analysis: Analysis;
  zoom: number;
  selection: [number, number] | null; // word index range
  showCuts: boolean;
  onRegionClick: (editIds: string[], t: number) => void;
};

function cssVar(name: string) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}
function alpha(hex: string, a: number) {
  const h = hex.replace("#", "");
  if (h.length !== 6) return hex;
  const n = parseInt(h, 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
}

/** Interactive waveform: scrub, zoom, time ruler, removed/review/selected regions. */
export default function Waveform({ player, peaks, timeline, analysis, zoom, selection, showCuts, onRegionClick }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const ruler = useRef<HTMLDivElement>(null);
  const ws = useRef<WaveSurfer | null>(null);
  const regions = useRef<RegionsPlugin | null>(null);
  const [theme, setTheme] = useState(() => document.documentElement.className);
  const clickRef = useRef(onRegionClick);
  clickRef.current = onRegionClick;

  useEffect(() => {
    const mo = new MutationObserver(() => setTheme(document.documentElement.className));
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
    return () => mo.disconnect();
  }, []);

  useEffect(() => {
    if (!box.current) return;
    const reg = RegionsPlugin.create();
    const w = WaveSurfer.create({
      container: box.current,
      media: player.audio,
      peaks: [peaks.data],
      duration: peaks.duration,
      height: 88,
      waveColor: cssVar("--wave"),
      progressColor: cssVar("--wave-played"),
      cursorColor: cssVar("--accent"),
      cursorWidth: 2,
      barWidth: 2,
      barGap: 1,
      barRadius: 2,
      normalize: true,
      dragToSeek: true,
      autoScroll: true,
      autoCenter: true,
      minPxPerSec: zoom,
      plugins: [
        reg,
        TimelinePlugin.create({
          container: ruler.current!,
          height: 18,
          style: { color: cssVar("--muted"), fontSize: "11px" },
        }),
      ],
    });
    reg.on("region-clicked", (r, e) => {
      e.stopPropagation();
      const ids = String(r.id).startsWith("cut:") ? String(r.id).slice(4).split(",").filter(Boolean) : String(r.id).startsWith("rev:") ? [String(r.id).slice(4)] : [];
      clickRef.current(ids, r.start);
      player.seek(r.start);
    });
    ws.current = w;
    regions.current = reg;
    return () => {
      w.destroy();
      ws.current = null;
    };
    // re-create on theme change so colours follow light/dark
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [peaks, theme]);

  useEffect(() => {
    try {
      ws.current?.zoom(zoom);
    } catch {
      /* not ready yet */
    }
  }, [zoom]);

  useEffect(() => {
    const reg = regions.current;
    if (!reg || !timeline) return;
    reg.clearRegions();
    const cut = cssVar("--cut");
    const review = cssVar("--review");
    const accent = cssVar("--accent");
    if (showCuts) {
      for (const c of timeline.cuts) {
        reg.addRegion({
          id: `cut:${c.edit_ids.join(",")}`,
          start: c.start,
          end: c.end,
          color: alpha(cut, c.categories.includes("dead_spaces") && c.edit_ids.length === 0 ? 0.1 : 0.2),
          drag: false,
          resize: false,
        });
      }
    }
    const words = analysis.transcript.words;
    for (const e of analysis.edits) {
      const st = timeline.edit_status[e.id];
      if (!st || !st.review || st.applied || st.user) continue;
      const r = e.range ?? e.span;
      if (!r) continue;
      reg.addRegion({
        id: `rev:${e.id}`,
        start: words[r[0]].start,
        end: words[r[1] - 1].end,
        color: alpha(review, 0.22),
        drag: false,
        resize: false,
      });
    }
    if (selection) {
      reg.addRegion({
        id: "sel",
        start: words[selection[0]].start,
        end: words[selection[1]].end,
        color: alpha(accent, 0.18),
        drag: false,
        resize: false,
      });
    }
  }, [timeline, analysis, selection, showCuts, theme, peaks]);

  return (
    <div className="select-none">
      <div ref={box} aria-label="Waveform. Click or drag to move the playhead." />
      <div ref={ruler} />
    </div>
  );
}
