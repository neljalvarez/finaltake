import { useCallback, useEffect, useRef, useState } from "react";
import { api, emptyState, type Analysis, type EditState, type Preset, type Settings, type Timeline } from "../lib/api";

export type Doc = { preset: Preset; settings: Partial<Settings>; state: EditState };

const MAX_HISTORY = 200;

/** Editor document with undo/redo, server-computed timelines and autosave. */
export function useEditor(id: string, initialPreset: Preset) {
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [doc, setDoc] = useState<Doc | null>(null);
  const [past, setPast] = useState<Doc[]>([]);
  const [future, setFuture] = useState<Doc[]>([]);
  const [timeline, setTimeline] = useState<Timeline | null>(null);
  const [autoTimeline, setAutoTimeline] = useState<Timeline | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState<"idle" | "saving" | "saved" | "error">("idle");
  const seq = useRef(0);
  const autoSeq = useRef(0);
  const loaded = useRef(false);

  // initial load
  useEffect(() => {
    let alive = true;
    Promise.all([api.analysis(id), api.getState(id)])
      .then(([a, s]) => {
        if (!alive) return;
        setAnalysis(a);
        setDoc({
          preset: (s.preset as Preset) || initialPreset,
          settings: s.settings || {},
          state: { ...emptyState(), ...(s.state || {}) },
        });
      })
      .catch((e) => alive && setError(e.message));
    return () => {
      alive = false;
    };
  }, [id, initialPreset]);

  // current timeline
  useEffect(() => {
    if (!doc || !analysis) return;
    const my = ++seq.current;
    const t = setTimeout(() => {
      api
        .timeline(id, doc.preset, doc.settings, doc.state)
        .then((tl) => my === seq.current && setTimeline(tl))
        .catch((e) => my === seq.current && setError(e.message));
    }, 60);
    return () => clearTimeout(t);
  }, [id, doc, analysis]);

  // automatic (untouched) timeline for comparison playback
  const presetKey = doc ? JSON.stringify([doc.preset, doc.settings]) : "";
  useEffect(() => {
    if (!doc || !analysis) return;
    const my = ++autoSeq.current;
    api
      .timeline(id, doc.preset, doc.settings, emptyState())
      .then((tl) => my === autoSeq.current && setAutoTimeline(tl))
      .catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, presetKey, analysis]);

  // autosave
  useEffect(() => {
    if (!doc) return;
    if (!loaded.current) {
      loaded.current = true;
      return;
    }
    setSaving("saving");
    const t = setTimeout(() => {
      api
        .saveState(id, doc.preset, doc.settings, doc.state)
        .then(() => setSaving("saved"))
        .catch(() => setSaving("error"));
    }, 700);
    return () => clearTimeout(t);
  }, [id, doc]);

  const commit = useCallback((fn: (d: Doc) => Doc) => {
    setDoc((d) => {
      if (!d) return d;
      const next = fn(structuredClone(d));
      setPast((p) => [...p.slice(-MAX_HISTORY + 1), d]);
      setFuture([]);
      return next;
    });
  }, []);

  const undo = useCallback(() => {
    setPast((p) => {
      if (!p.length) return p;
      const prev = p[p.length - 1];
      setDoc((d) => {
        if (d) setFuture((f) => [d, ...f]);
        return prev;
      });
      return p.slice(0, -1);
    });
  }, []);

  const redo = useCallback(() => {
    setFuture((f) => {
      if (!f.length) return f;
      const next = f[0];
      setDoc((d) => {
        if (d) setPast((p) => [...p, d]);
        return next;
      });
      return f.slice(1);
    });
  }, []);

  const reloadAnalysis = useCallback((a: Analysis) => {
    setAnalysis(a);
    // edit ids may change after re-analysis; keep word-level and pause decisions only
    commit((d) => ({ ...d, state: { ...d.state, edits: {}, takes: {} } }));
  }, [commit]);

  return {
    analysis,
    doc,
    timeline,
    autoTimeline,
    error,
    saving,
    commit,
    undo,
    redo,
    canUndo: past.length > 0,
    canRedo: future.length > 0,
    reloadAnalysis,
  };
}
