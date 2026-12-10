import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Button, Logo, Spinner, ThemeToggle } from "../components/ui";
import { api, recent, type Preset, type ProjectInfo, type Settings } from "../lib/api";
import { fmt, outToSrc, srcToOut } from "../lib/time";
import Details from "./Details";
import ExportDialog from "./ExportDialog";
import { usePlayer, usePlayerTime, type PlayMode } from "./player";
import Sidebar, { type Panel } from "./Sidebar";
import Transcript from "./Transcript";
import { useEditor } from "./useEditor";
import Waveform from "./Waveform";

const SPEEDS = [0.75, 1, 1.25, 1.5, 2];

function Clock({ player, segs }: { player: ReturnType<typeof usePlayer>; segs: { src_start: number; src_end: number; out_start: number; out_end: number }[] | null }) {
  const t = usePlayerTime(player);
  const edited = player.mode !== "original" && segs;
  return (
    <span className="tnum text-sm text-ink">
      {fmt(edited ? srcToOut(segs as never, t) : t, true)}
      <span className="ml-1.5 text-[12px] text-muted">{edited ? "edited" : "original"}</span>
    </span>
  );
}

export default function Editor({ info }: { info: ProjectInfo }) {
  const id = info.project.id;
  const nav = useNavigate();
  const ed = useEditor(id, info.project.preset);
  const player = usePlayer(api.previewUrl(id));
  const [peaks, setPeaks] = useState<{ data: number[]; duration: number } | null>(null);
  const [panel, setPanel] = useState<Panel>({ type: "overview" });
  const [selection, setSelection] = useState<[number, number] | null>(null);
  const [focusEdit, setFocusEdit] = useState<string | null>(null);
  const [zoom, setZoom] = useState(40);
  const [query, setQuery] = useState("");
  const [exporting, setExporting] = useState(false);
  const [follow, setFollow] = useState(true);
  const [mobileEdits, setMobileEdits] = useState(false);
  const search = useRef<HTMLInputElement>(null);
  const { analysis, doc, timeline, autoTimeline, commit } = ed;

  useEffect(() => {
    api.peaks(id).then(setPeaks).catch(() => setPeaks(null));
  }, [id]);

  // feed the player the right segments for the chosen comparison mode
  useEffect(() => {
    const segs = player.mode === "auto" ? autoTimeline?.segments : timeline?.segments;
    player.setSegments(segs ?? null);
  }, [player, player.mode, timeline, autoTimeline]);

  const setPreset = useCallback(
    (p: Preset) => commit((d) => ({ ...d, preset: p, settings: p === "custom" ? d.settings : {} })),
    [commit],
  );
  const setSettings = useCallback(
    (s: Partial<Settings>) =>
      commit((d) => {
        const base = d.preset === "custom" ? d.settings : { ...(timeline?.settings ?? {}) };
        const clean: Partial<Settings> = { ...base, ...s };
        delete (clean as Record<string, unknown>).preset;
        return { ...d, preset: "custom", settings: clean };
      }),
    [commit, timeline],
  );

  const actions = useMemo(
    () => ({
      setApplied: (eid: string, applied: boolean) => commit((d) => ((d.state.edits[eid] = { applied }), d)),
      setTake: (eid: string, take: number) => commit((d) => ((d.state.takes[eid] = take), d)),
      play: (a: number, b: number) => player.playRange(a, b),
      focus: (eid: string | null) => {
        setFocusEdit(eid);
        const e = analysis?.edits.find((x) => x.id === eid);
        const r = e?.range ?? e?.span;
        if (r && analysis) player.seek(analysis.transcript.words[r[0]].start);
      },
      setWords: (range: [number, number], v: "keep" | "remove") =>
        commit((d) => {
          for (let k = range[0]; k <= range[1]; k++) d.state.words[String(k)] = v;
          return d;
        }),
      toggleGap: (gid: string, restored: boolean) =>
        commit((d) => {
          if (restored) d.state.gaps[gid] = "keep";
          else delete d.state.gaps[gid];
          return d;
        }),
      setSettings,
      seek: (t: number) => player.seek(t),
      saveScript: async (text: string, file: File | null) => {
        const a = await api.setScript(id, text, file);
        ed.reloadAnalysis(a);
      },
    }),
    [commit, player, analysis, setSettings, id, ed],
  );

  const onSelect = useCallback(
    (r: [number, number] | null, opts?: { seek?: boolean }) => {
      setSelection(r);
      if (!r || !analysis) return;
      if (opts?.seek) player.seek(analysis.transcript.words[r[0]].start);
      // focus the edit under the first selected word, if any
      const e = analysis.edits.find((x) => {
        const rr = x.range ?? x.span;
        return rr && r[0] >= rr[0] && r[0] < rr[1];
      });
      setFocusEdit(e ? e.id : null);
    },
    [analysis, player],
  );

  const setMode = (m: PlayMode) => {
    const t = player.now();
    const from = player.mode === "auto" ? autoTimeline?.segments : timeline?.segments;
    const to = m === "auto" ? autoTimeline?.segments : timeline?.segments;
    // keep the playhead on the same moment of speech when switching
    if (player.mode !== "original" && m !== "original" && from && to) player.seek(outToSrc(to, srcToOut(from, t)));
    player.setMode(m);
  };

  // keyboard shortcuts
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (e.target as HTMLElement)?.isContentEditable) {
        if (e.key === "Escape") (e.target as HTMLElement).blur();
        return;
      }
      if (document.querySelector("dialog[open]")) return;
      const mod = e.metaKey || e.ctrlKey;
      if (mod && e.key.toLowerCase() === "z") {
        e.preventDefault();
        if (e.shiftKey) ed.redo();
        else ed.undo();
      } else if (mod && e.key.toLowerCase() === "y") {
        e.preventDefault();
        ed.redo();
      } else if (e.key === " ") {
        e.preventDefault();
        player.toggle();
      } else if ((e.key === "Delete" || e.key === "Backspace") && selection) {
        e.preventDefault();
        actions.setWords(selection, "remove");
      } else if (e.key.toLowerCase() === "k" && selection && !mod) {
        actions.setWords(selection, "keep");
      } else if (e.key === "Escape") {
        setSelection(null);
        setFocusEdit(null);
      } else if (e.key === "/") {
        e.preventDefault();
        search.current?.focus();
      } else if (e.key === "1") setMode("original");
      else if (e.key === "2") setMode("auto");
      else if (e.key === "3") setMode("current");
      else if (e.key === "ArrowLeft") player.seek(player.now() - 2);
      else if (e.key === "ArrowRight") player.seek(player.now() + 2);
      else if (e.key === "+" || e.key === "=") setZoom((z) => Math.min(400, z * 1.5));
      else if (e.key === "-") setZoom((z) => Math.max(5, z / 1.5));
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  });

  const jumpToMatch = () => {
    if (!analysis || !query.trim()) return;
    const q = query.trim().toLowerCase();
    const words = analysis.transcript.words;
    const start = selection ? selection[0] + 1 : 0;
    for (let n = 0; n < words.length; n++) {
      const i = (start + n) % words.length;
      if (words[i].text.toLowerCase().replace(/[^\p{L}\p{N}' ]/gu, "").startsWith(q.split(/\s+/)[0])) {
        onSelect([i, i], { seek: true });
        return;
      }
    }
  };

  const deleteProject = async () => {
    if (!confirm("Delete this project from the server? The uploaded recording and all exports will be removed. This can't be undone.")) return;
    await api.remove(id).catch(() => undefined);
    recent.remove(id);
    nav("/");
  };

  if (ed.error && !timeline)
    return (
      <div className="grid h-full place-items-center p-6 text-center">
        <div>
          <p className="text-cut">{ed.error}</p>
          <Button className="mt-4" onClick={() => location.reload()}>Reload</Button>
        </div>
      </div>
    );
  if (!analysis || !doc || !timeline)
    return (
      <div className="grid h-full place-items-center text-muted">
        <span className="flex items-center gap-2"><Spinner /> Opening editor</span>
      </div>
    );

  const saved = timeline.original_duration - timeline.edited_duration;
  const modes: { id: PlayMode; label: string; title: string }[] = [
    { id: "original", label: "Original", title: "Hear the raw recording (1)" },
    { id: "auto", label: "Auto", title: "Hear FinalTake's automatic edit (2)" },
    { id: "current", label: "Your edit", title: "Hear the edit including your changes (3)" },
  ];

  return (
    <div className="flex h-full flex-col">
      {/* toolbar */}
      <header className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line bg-surface px-4 py-2">
        <Logo small />
        <span className="h-5 w-px bg-line" aria-hidden />
        <h1 className="max-w-[28ch] truncate text-sm font-medium text-ink" title={info.project.name}>{info.project.name}</h1>
        <span className="tnum text-sm text-muted" title="Original length → edited length">
          {fmt(timeline.original_duration)} <span aria-hidden>→</span> <span className="text-ink">{fmt(timeline.edited_duration)}</span>
          {saved > 0.5 && <span className="ml-1.5 text-accent">−{fmt(saved)}</span>}
        </span>
        <span className="text-[12px] text-muted" aria-live="polite">
          {ed.saving === "saving" ? "Saving" : ed.saving === "saved" ? "Saved" : ed.saving === "error" ? "Not saved" : ""}
        </span>
        <div className="ml-auto flex items-center gap-2">
          <div className="flex">
            <Button variant="ghost" size="sm" onClick={ed.undo} disabled={!ed.canUndo} title="Undo (Ctrl/⌘ Z)" aria-label="Undo">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden><path d="M9 14L4 9l5-5" /><path d="M4 9h11a5 5 0 0 1 0 10h-3" /></svg>
            </Button>
            <Button variant="ghost" size="sm" onClick={ed.redo} disabled={!ed.canRedo} title="Redo (Shift Ctrl/⌘ Z)" aria-label="Redo">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden><path d="M15 14l5-5-5-5" /><path d="M20 9H9a5 5 0 0 0 0 10h3" /></svg>
            </Button>
          </div>
          <div className="inline-flex rounded-md bg-sunken p-0.5" role="radiogroup" aria-label="Playback version">
            {modes.map((m) => (
              <button
                key={m.id}
                role="radio"
                aria-checked={player.mode === m.id}
                title={m.title}
                onClick={() => setMode(m.id)}
                className={`rounded px-2.5 py-1 text-[13px] font-medium whitespace-nowrap ${player.mode === m.id ? "bg-surface text-ink shadow-[0_0_0_1px_var(--line)]" : "text-muted hover:text-ink"}`}
              >
                {m.label}
              </button>
            ))}
          </div>
          <Button variant="outline" className="md:hidden" onClick={() => setMobileEdits((m) => !m)} aria-expanded={mobileEdits}>
            Edits
          </Button>
          <ThemeToggle />
          <Button variant="primary" onClick={() => setExporting(true)}>Export</Button>
        </div>
      </header>

      {doc.state.bypass && (
        <div className="flex items-center justify-between border-b border-line bg-review-soft px-4 py-1.5 text-sm text-ink">
          All edits are turned off. You're hearing and exporting the original recording.
          <Button size="sm" onClick={() => commit((d) => ((d.state.bypass = false), d))}>Turn edits back on</Button>
        </div>
      )}

      <div className="grid min-h-0 flex-1 grid-cols-1 md:grid-cols-[240px_1fr] xl:grid-cols-[240px_1fr_340px]">
        <div className="hidden min-h-0 border-r border-line bg-surface md:block">
          <Sidebar
            analysis={analysis}
            timeline={timeline}
            preset={doc.preset}
            bypass={doc.state.bypass}
            panel={panel}
            setPanel={(p) => {
              setPanel(p);
              setFocusEdit(null);
            }}
            onPreset={setPreset}
            onBypass={(b) => commit((d) => ((d.state.bypass = b), d))}
            onDelete={deleteProject}
          />
        </div>

        <main className="flex min-h-0 flex-col">
          <div className="flex items-center gap-3 border-b border-line px-6 py-2">
            <div className="relative flex-1">
              <input
                ref={search}
                type="search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && jumpToMatch()}
                placeholder="Search transcript"
                aria-label="Search transcript"
                className="h-8 w-full max-w-xs rounded-md border border-line bg-surface px-2.5 text-sm text-ink placeholder:text-muted"
              />
            </div>
            <label className="flex items-center gap-1.5 text-[13px] text-muted">
              <input type="checkbox" className="accent-[var(--accent)]" checked={follow} onChange={(e) => setFollow(e.target.checked)} />
              Follow playback
            </label>
          </div>
          <div data-scroll className="min-h-0 flex-1 overflow-y-auto px-6 py-6 sm:px-10">
            <Transcript
              analysis={analysis}
              timeline={timeline}
              player={player}
              selection={selection}
              focusEdit={focusEdit}
              query={query}
              onSelect={onSelect}
              onToggleGap={actions.toggleGap}
              follow={follow}
            />
          </div>
        </main>

        <div className="hidden min-h-0 border-l border-line bg-surface xl:block">
          <Details
            analysis={analysis}
            timeline={timeline}
            panel={panel}
            preset={doc.preset}
            settings={doc.settings}
            selection={selection}
            focusEdit={focusEdit}
            actions={actions}
          />
        </div>
      </div>

      {mobileEdits && (
        <div className="fixed inset-x-0 top-0 bottom-0 z-20 flex flex-col bg-surface md:hidden" role="dialog" aria-label="Edits">
          <div className="flex items-center justify-between border-b border-line px-4 py-2">
            <span className="font-semibold">Edits</span>
            <Button variant="ghost" onClick={() => setMobileEdits(false)}>Done</Button>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto">
            <Sidebar
              analysis={analysis}
              timeline={timeline}
              preset={doc.preset}
              bypass={doc.state.bypass}
              panel={panel}
              setPanel={(p) => setPanel(p)}
              onPreset={setPreset}
              onBypass={(b) => commit((d) => ((d.state.bypass = b), d))}
              onDelete={deleteProject}
            />
            {panel.type !== "overview" && (
              <div className="border-t border-line">
                <Details analysis={analysis} timeline={timeline} panel={panel} preset={doc.preset} settings={doc.settings} selection={null} focusEdit={focusEdit} actions={actions} />
              </div>
            )}
          </div>
        </div>
      )}

      {/* compact details for smaller screens */}
      {(selection || focusEdit) && (
        <div className="max-h-[45vh] overflow-y-auto border-t border-line bg-surface xl:hidden">
          <Details analysis={analysis} timeline={timeline} panel={{ type: "overview" }} preset={doc.preset} settings={doc.settings} selection={selection} focusEdit={focusEdit} actions={actions} />
        </div>
      )}

      {/* timeline */}
      <footer className="border-t border-line bg-surface">
        <div className="flex flex-wrap items-center gap-3 px-4 pt-2">
          <button
            onClick={player.toggle}
            className="grid size-9 place-items-center rounded-full bg-ink text-bg hover:opacity-90"
            aria-label={player.playing ? "Pause (Space)" : "Play (Space)"}
          >
            {player.playing ? (
              <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden><rect x="2" y="1" width="3" height="10" fill="currentColor" /><rect x="7" y="1" width="3" height="10" fill="currentColor" /></svg>
            ) : (
              <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden><path d="M2.5 1l8.5 5-8.5 5z" fill="currentColor" /></svg>
            )}
          </button>
          <Clock player={player} segs={player.mode === "auto" ? autoTimeline?.segments ?? null : timeline.segments} />
          <label className="ml-auto flex items-center gap-1.5 text-[13px] text-muted">
            Speed
            <select value={player.rate} onChange={(e) => player.setRate(Number(e.target.value))} className="rounded border border-line bg-surface px-1 py-0.5 text-ink">
              {SPEEDS.map((s) => (
                <option key={s} value={s}>{s}×</option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-1.5 text-[13px] text-muted">
            Zoom
            <input type="range" min={5} max={400} value={zoom} onChange={(e) => setZoom(Number(e.target.value))} className="w-28 accent-[var(--accent)]" aria-label="Waveform zoom" />
          </label>
        </div>
        <div className="px-4 pb-2">
          {peaks ? (
            <Waveform
              player={player}
              peaks={peaks}
              timeline={timeline}
              analysis={analysis}
              zoom={zoom}
              selection={selection}
              showCuts={player.mode !== "original"}
              onRegionClick={(ids) => {
                const eid = ids.find((x) => analysis.edits.some((e) => e.id === x));
                if (eid) setFocusEdit(eid);
              }}
            />
          ) : (
            <div className="grid h-[106px] place-items-center text-sm text-muted">Loading waveform</div>
          )}
        </div>
      </footer>

      {exporting && <ExportDialog id={id} doc={doc} editedDuration={timeline.edited_duration} onClose={() => setExporting(false)} />}
    </div>
  );
}
