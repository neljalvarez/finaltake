import type { Segment } from "./api";

export function fmt(t: number, ms = false): string {
  if (!isFinite(t) || t < 0) t = 0;
  const h = Math.floor(t / 3600);
  const m = Math.floor((t % 3600) / 60);
  const s = Math.floor(t % 60);
  const base = (h ? `${h}:${String(m).padStart(2, "0")}` : `${m}`) + `:${String(s).padStart(2, "0")}`;
  return ms ? `${base}.${String(Math.floor((t % 1) * 10))}` : base;
}

export function fmtDelta(s: number): string {
  if (s < 60) return `${s.toFixed(s < 10 ? 1 : 0)}s`;
  return `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`;
}

/** Index of the segment containing source time t, or -1. */
export function segmentAt(segs: Segment[], t: number): number {
  let lo = 0;
  let hi = segs.length - 1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (t < segs[mid].src_start) hi = mid - 1;
    else if (t >= segs[mid].src_end) lo = mid + 1;
    else return mid;
  }
  return -1;
}

/** First segment starting after t. */
export function nextSegment(segs: Segment[], t: number): number {
  for (let i = 0; i < segs.length; i++) if (segs[i].src_start >= t - 1e-4) return i;
  return -1;
}

/** Map an original-recording time to edited time. */
export function srcToOut(segs: Segment[], t: number): number {
  const i = segmentAt(segs, t);
  if (i >= 0) return segs[i].out_start + (t - segs[i].src_start);
  const n = nextSegment(segs, t);
  if (n >= 0) return segs[n].out_start;
  return segs.length ? segs[segs.length - 1].out_end : 0;
}

/** Map an edited time back to the original recording. */
export function outToSrc(segs: Segment[], t: number): number {
  for (const s of segs) if (t < s.out_end) return s.src_start + Math.max(0, t - s.out_start);
  return segs.length ? segs[segs.length - 1].src_end : 0;
}
