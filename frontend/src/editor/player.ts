import { useEffect, useRef, useState } from "react";
import type { Segment } from "../lib/api";
import { nextSegment, segmentAt } from "../lib/time";

export type PlayMode = "original" | "auto" | "current";

/**
 * Plays the original preview audio. In "auto"/"current" mode it skips every
 * removed region in real time, so edits are audible instantly without
 * re-rendering. (Exports are rendered properly with crossfades on the server.)
 */
export function usePlayer(src: string | null) {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const segsRef = useRef<Segment[] | null>(null);
  const modeRef = useRef<PlayMode>("current");
  const stopAt = useRef<number | null>(null);
  const [mode, setModeState] = useState<PlayMode>("current");
  const [playing, setPlaying] = useState(false);
  const [rate, setRateState] = useState(1);
  const listeners = useRef(new Set<(t: number) => void>());

  if (!audioRef.current && typeof Audio !== "undefined") {
    const a = new Audio();
    a.preload = "auto";
    audioRef.current = a;
    // Read-only hook used by the end-to-end playback test.
    (window as unknown as { __ftNow?: () => number }).__ftNow = () => a.currentTime;
  }

  useEffect(() => {
    const a = audioRef.current!;
    if (src && a.src !== new URL(src, location.href).href) a.src = src;
    const onPlay = () => setPlaying(true);
    const onPause = () => setPlaying(false);
    a.addEventListener("play", onPlay);
    a.addEventListener("pause", onPause);
    a.addEventListener("ended", onPause);
    return () => {
      a.removeEventListener("play", onPlay);
      a.removeEventListener("pause", onPause);
      a.removeEventListener("ended", onPause);
    };
  }, [src]);

  useEffect(() => () => audioRef.current?.pause(), []);

  // playback loop: skip removed regions, honour range stops, notify listeners
  useEffect(() => {
    let raf = 0;
    const LOOKAHEAD = 0.012;
    const loop = () => {
      const a = audioRef.current!;
      let t = a.currentTime;
      if (!a.paused) {
        if (stopAt.current !== null && t >= stopAt.current) {
          a.pause();
          stopAt.current = null;
        } else if (modeRef.current !== "original" && segsRef.current && stopAt.current === null) {
          const segs = segsRef.current;
          if (segmentAt(segs, t + LOOKAHEAD) < 0 || segmentAt(segs, t) < 0) {
            const n = nextSegment(segs, t);
            if (n < 0) {
              a.pause();
            } else if (segs[n].src_start > t) {
              a.currentTime = segs[n].src_start;
              t = segs[n].src_start;
            }
          }
        }
      }
      listeners.current.forEach((f) => f(t));
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, []);

  const api = {
    audio: audioRef.current!,
    mode,
    playing,
    now: () => audioRef.current!.currentTime,
    rate,
    setSegments(segs: Segment[] | null) {
      segsRef.current = segs;
    },
    setMode(m: PlayMode) {
      modeRef.current = m;
      setModeState(m);
    },
    toggle() {
      const a = audioRef.current!;
      if (a.paused) {
        stopAt.current = null;
        // starting inside a removed region in edited mode: jump to the next kept audio
        if (modeRef.current !== "original" && segsRef.current) {
          const segs = segsRef.current;
          if (segmentAt(segs, a.currentTime) < 0) {
            const n = nextSegment(segs, a.currentTime);
            a.currentTime = n >= 0 ? segs[n].src_start : 0;
          }
        }
        void a.play().catch(() => undefined);
      } else a.pause();
    },
    pause() {
      audioRef.current!.pause();
    },
    seek(t: number) {
      const a = audioRef.current!;
      a.currentTime = Math.max(0, Math.min(t, a.duration || t));
      listeners.current.forEach((f) => f(a.currentTime));
    },
    /** Play [from, to) of the original recording, ignoring edits (for auditioning takes). */
    playRange(from: number, to: number) {
      const a = audioRef.current!;
      a.currentTime = from;
      stopAt.current = to;
      void a.play().catch(() => undefined);
    },
    setRate(r: number) {
      const a = audioRef.current!;
      a.playbackRate = r;
      a.preservesPitch = true;
      setRateState(r);
    },
    subscribe(f: (t: number) => void) {
      listeners.current.add(f);
      return () => {
        listeners.current.delete(f);
      };
    },
  };
  return api;
}

export type Player = ReturnType<typeof usePlayer>;

/** Current playback time, throttled for display (re-renders ~12 times per second at most). */
export function usePlayerTime(p: Player, intervalMs = 80) {
  const [t, setT] = useState(0);
  useEffect(() => {
    let last = 0;
    return p.subscribe((x) => {
      const n = performance.now();
      if (n - last >= intervalMs) {
        last = n;
        setT(x);
      }
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return t;
}
