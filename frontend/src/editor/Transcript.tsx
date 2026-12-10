import { memo, useEffect, useMemo, useRef } from "react";
import type { Analysis, Timeline } from "../lib/api";
import type { Player } from "./player";

type Props = {
  analysis: Analysis;
  timeline: Timeline;
  player: Player;
  selection: [number, number] | null;
  focusEdit: string | null;
  query: string;
  onSelect: (range: [number, number] | null, opts?: { seek?: boolean }) => void;
  onToggleGap: (gapId: string, restored: boolean) => void;
  follow: boolean;
};

const SENT_END = /[.!?]["'”’)]*$/;

function TranscriptView({ analysis, timeline, player, selection, focusEdit, query, onSelect, onToggleGap, follow }: Props) {
  const words = analysis.transcript.words;
  const refs = useRef<(HTMLSpanElement | null)[]>([]);
  const anchor = useRef<number | null>(null);
  const dragging = useRef(false);

  const editById = useMemo(() => Object.fromEntries(analysis.edits.map((e) => [e.id, e])), [analysis.edits]);

  const reviewOf = useMemo(() => {
    const m: (string | null)[] = new Array(words.length).fill(null);
    for (const e of analysis.edits) {
      const st = timeline.edit_status[e.id];
      if (!st || !st.review || st.applied || st.user) continue;
      const r = e.range ?? e.span;
      if (!r) continue;
      if (e.kind === "retake" && e.attempts && e.default_take !== undefined) {
        // highlight only what would be removed
        const win = e.attempts[e.default_take];
        for (let k = r[0]; k < r[1]; k++) if (!(win.start <= k && k < win.end)) m[k] = e.id;
      } else for (let k = r[0]; k < r[1]; k++) m[k] = e.id;
    }
    return m;
  }, [analysis.edits, timeline.edit_status, words.length]);

  const focusSet = useMemo(() => {
    const s = new Set<number>();
    const e = focusEdit ? editById[focusEdit] : null;
    const r = e ? (e.range ?? e.span) : null;
    if (r) for (let k = r[0]; k < r[1]; k++) s.add(k);
    return s;
  }, [focusEdit, editById]);

  const gapAfter = useMemo(() => {
    const m = new Map<number, (typeof timeline.pauses)[number]>();
    for (const p of timeline.pauses) if (p.id && p.original >= 0.8) m.set(Number(p.id.slice(1)), p);
    return m;
  }, [timeline.pauses]);

  const matches = useMemo(() => {
    const q = query.trim().toLowerCase();
    const s = new Set<number>();
    if (!q) return s;
    const qs = q.split(/\s+/);
    const norm = (t: string) => t.toLowerCase().replace(/[^\p{L}\p{N}']/gu, "");
    for (let i = 0; i + qs.length <= words.length; i++) {
      let ok = true;
      for (let j = 0; j < qs.length; j++) {
        const w = norm(words[i + j].text);
        if (j === qs.length - 1 ? !w.startsWith(norm(qs[j])) : w !== norm(qs[j])) {
          ok = false;
          break;
        }
      }
      if (ok) for (let j = 0; j < qs.length; j++) s.add(i + j);
    }
    return s;
  }, [query, words]);

  // current-word highlight without re-rendering
  useEffect(() => {
    let last = -1;
    const starts = words.map((w) => w.start);
    return player.subscribe((t) => {
      let lo = 0;
      let hi = starts.length - 1;
      let idx = -1;
      while (lo <= hi) {
        const mid = (lo + hi) >> 1;
        if (starts[mid] <= t) {
          idx = mid;
          lo = mid + 1;
        } else hi = mid - 1;
      }
      if (idx >= 0 && t > words[idx].end + 0.15) idx = -1;
      if (idx !== last) {
        if (last >= 0) refs.current[last]?.classList.remove("now");
        if (idx >= 0) {
          const el = refs.current[idx];
          el?.classList.add("now");
          if (el && follow && !player.audio.paused) {
            const r = el.getBoundingClientRect();
            const parent = el.closest("[data-scroll]") as HTMLElement | null;
            const pr = parent?.getBoundingClientRect();
            if (pr && (r.top < pr.top + 40 || r.bottom > pr.bottom - 40)) el.scrollIntoView({ block: "center", behavior: "smooth" });
          }
        }
        last = idx;
      }
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [words, follow]);

  useEffect(() => {
    const up = () => (dragging.current = false);
    window.addEventListener("mouseup", up);
    return () => window.removeEventListener("mouseup", up);
  }, []);

  useEffect(() => {
    if (focusEdit) {
      const e = editById[focusEdit];
      const r = e?.range ?? e?.span;
      if (r) refs.current[r[0]]?.scrollIntoView({ block: "center", behavior: "smooth" });
    }
  }, [focusEdit, editById]);

  const cls = (i: number) => {
    const tw = timeline.words[i];
    const c = ["w"];
    if (tw?.removed) {
      const src = tw.source;
      if (src === "manual") c.push("manual");
      else if (src && editById[src]?.kind === "filler") c.push("filler");
      else c.push("cut");
    } else if (reviewOf[i]) c.push("review");
    if (selection && i >= selection[0] && i <= selection[1]) c.push("sel");
    if (focusSet.has(i)) c.push("focus");
    if (matches.has(i)) c.push("underline decoration-review decoration-2 underline-offset-4");
    return c.join(" ");
  };

  const paragraphs: number[][] = [];
  let cur: number[] = [];
  for (let i = 0; i < words.length; i++) {
    cur.push(i);
    const next = words[i + 1];
    if (next && SENT_END.test(words[i].text) && next.start - words[i].end >= 1.4) {
      paragraphs.push(cur);
      cur = [];
    }
  }
  if (cur.length) paragraphs.push(cur);

  return (
    <div
      className="max-w-[72ch] space-y-5 text-[17px] leading-[1.9] text-ink select-none"
      role="listbox"
      aria-multiselectable
      aria-label="Transcript. Click a word to select it, shift-click or drag to select a range."
    >
      {paragraphs.map((p, pi) => (
        <p key={pi}>
          <span className="tnum mr-2 inline-block w-10 text-right align-baseline text-xs text-muted">{fmtShort(words[p[0]].start)}</span>
          {p.map((i) => {
            const gap = gapAfter.get(i);
            return (
              <span key={i}>
                <span
                  ref={(el) => {
                    refs.current[i] = el;
                  }}
                  role="option"
                  aria-selected={!!selection && i >= selection[0] && i <= selection[1]}
                  className={cls(i)}
                  title={tooltip(i)}
                  onMouseDown={(e) => {
                    e.preventDefault();
                    // move keyboard focus off any control so shortcuts (Delete, K) act on the selection
                    (document.activeElement as HTMLElement | null)?.blur?.();
                    if (e.shiftKey && anchor.current !== null) {
                      onSelect([Math.min(anchor.current, i), Math.max(anchor.current, i)], { seek: false });
                    } else {
                      anchor.current = i;
                      dragging.current = true;
                      onSelect([i, i], { seek: true });
                    }
                  }}
                  onMouseEnter={() => {
                    if (dragging.current && anchor.current !== null)
                      onSelect([Math.min(anchor.current, i), Math.max(anchor.current, i)], { seek: false });
                  }}
                >
                  {words[i].text}
                </span>
                {gap ? (
                  <button
                    onClick={() => onToggleGap(gap.id!, !gap.restored)}
                    className={`mx-0.5 rounded px-1 align-[2px] text-[11px] leading-4 tnum ${
                      gap.restored ? "bg-sunken text-ink-2" : "bg-sunken text-muted line-through decoration-cut/60"
                    }`}
                    title={gap.restored ? "Pause kept at full length. Click to shorten it." : `Pause shortened from ${gap.original.toFixed(1)}s to ${gap.kept.toFixed(2)}s. Click to keep the full pause.`}
                  >
                    {gap.original.toFixed(1)}s
                  </button>
                ) : (
                  " "
                )}
              </span>
            );
          })}
        </p>
      ))}
    </div>
  );

  function tooltip(i: number) {
    const tw = timeline.words[i];
    const w = words[i];
    const parts = [`${w.start.toFixed(2)}s`];
    if (tw?.removed && tw.source && editById[tw.source]) parts.push(editById[tw.source].reason);
    else if (tw?.removed) parts.push("Removed by you");
    else if (reviewOf[i]) parts.push("Needs review: " + editById[reviewOf[i]!].reason);
    if (w.prob < 0.5) parts.push("low transcription confidence");
    return parts.join(" | ");
  }
}

function fmtShort(t: number) {
  const m = Math.floor(t / 60);
  const s = Math.floor(t % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}

export default memo(TranscriptView);
