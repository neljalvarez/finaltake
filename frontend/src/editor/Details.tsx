import { useState } from "react";
import { Button, CATEGORY_LABEL, Kbd, Spinner } from "../components/ui";
import type { Analysis, Edit, Preset, Settings, Timeline } from "../lib/api";
import { fmt } from "../lib/time";
import type { Panel } from "./Sidebar";

type Actions = {
  setApplied: (id: string, applied: boolean) => void;
  setTake: (id: string, take: number) => void;
  play: (from: number, to: number) => void;
  focus: (id: string | null) => void;
  setWords: (range: [number, number], v: "keep" | "remove") => void;
  toggleGap: (id: string, restored: boolean) => void;
  setSettings: (s: Partial<Settings>) => void;
  seek: (t: number) => void;
  saveScript: (text: string, file: File | null) => Promise<void>;
};

type Props = {
  analysis: Analysis;
  timeline: Timeline;
  panel: Panel;
  preset: Preset;
  settings: Partial<Settings>;
  selection: [number, number] | null;
  focusEdit: string | null;
  actions: Actions;
};

const pct = (c: number) => `${Math.round(c * 100)}%`;

function status(e: Edit, t: Timeline) {
  const st = t.edit_status[e.id];
  if (!st) return { label: "", tone: "" };
  if (e.kind === "retake" && st.user)
    return st.take === -1 ? { label: "All takes kept by you", tone: "text-accent" } : { label: `Using take ${(st.take ?? 0) + 1}, your choice`, tone: "text-accent" };
  if (e.kind === "retake" && st.applied) return { label: `Using take ${(st.take ?? 0) + 1}`, tone: "text-cut" };
  if (st.applied) return { label: st.user ? "Removed by you" : "Removed automatically", tone: "text-cut" };
  if (st.user) return { label: "Kept by you", tone: "text-accent" };
  if (st.review) return { label: "Needs review", tone: "text-review" };
  return { label: "Kept (low confidence)", tone: "text-muted" };
}

function EditCard({ e, analysis, timeline, actions, active }: { e: Edit; analysis: Analysis; timeline: Timeline; actions: Actions; active: boolean }) {
  const words = analysis.transcript.words;
  const st = timeline.edit_status[e.id];
  const s = status(e, timeline);
  const r = e.range ?? e.span!;
  const from = words[r[0]].start;
  const to = words[r[1] - 1].end;
  return (
    <div
      className={`rounded-lg border p-3 ${active ? "border-ink-2 bg-surface" : "border-line bg-surface hover:border-line-strong"}`}
      onClick={() => !active && actions.focus(e.id)}
    >
      <div className="flex items-center justify-between gap-2 text-[13px]">
        <span className="font-medium text-ink">{CATEGORY_LABEL[e.category]}</span>
        <span className={`tnum ${s.tone}`}>{s.label}</span>
      </div>
      <p className="mt-1 text-sm leading-snug text-ink-2">{e.reason}</p>
      <div className="mt-2 flex items-center gap-2 text-[12px] text-muted">
        <span className="tnum">{fmt(from)}</span>
        <span className="h-1 flex-1 overflow-hidden rounded-full bg-sunken" title={`Confidence ${pct(e.confidence)}`}>
          <span className="block h-full rounded-full bg-ink-2" style={{ width: pct(e.confidence) }} />
        </span>
        <span className="tnum">{pct(e.confidence)} sure</span>
      </div>
      {active && e.signals.length > 0 && <p className="mt-2 text-[12px] text-muted">Evidence: {e.signals.join("; ")}.</p>}

      {e.kind === "retake" && e.attempts ? (
        <div className="mt-3 space-y-1.5" role="radiogroup" aria-label="Choose a take">
          {e.attempts.map((a, k) => {
            const chosen = st?.take === k;
            return (
              <div key={k} className={`flex items-start gap-2 rounded-md border px-2 py-1.5 ${chosen ? "border-accent bg-accent-soft" : "border-line"}`}>
                <button
                  className="mt-0.5 grid size-6 shrink-0 place-items-center rounded text-ink-2 hover:bg-sunken"
                  onClick={(ev) => {
                    ev.stopPropagation();
                    actions.play(words[a.start].start, words[a.end - 1].end + 0.05);
                  }}
                  aria-label={`Play take ${k + 1}`}
                >
                  <svg width="10" height="10" viewBox="0 0 12 12" aria-hidden><path d="M2 1l9 5-9 5z" fill="currentColor" /></svg>
                </button>
                <label className="flex-1 cursor-pointer text-[13px] leading-snug">
                  <input
                    type="radio"
                    className="sr-only"
                    name={`take-${e.id}`}
                    checked={chosen}
                    onChange={() => actions.setTake(e.id, k)}
                  />
                  <span className="text-muted">
                    Take {k + 1}
                    {!a.complete ? " (incomplete)" : ""}
                    {k === e.default_take ? ", suggested" : ""}:{" "}
                  </span>
                  <span className="text-ink">{a.text}</span>
                </label>
              </div>
            );
          })}
          <div className="flex gap-2 pt-1">
            <Button size="sm" variant={st?.take === -1 ? "primary" : "outline"} onClick={() => actions.setTake(e.id, -1)}>
              Keep all takes
            </Button>
            {st?.take === -1 && (
              <Button size="sm" onClick={() => actions.setTake(e.id, e.default_take ?? e.attempts!.length - 1)}>
                Use suggested take
              </Button>
            )}
          </div>
        </div>
      ) : (
        <div className="mt-3 flex gap-2">
          <Button size="sm" onClick={(ev) => (ev.stopPropagation(), actions.play(Math.max(0, from - 1), to + 1))}>
            Listen
          </Button>
          {st?.applied ? (
            <Button size="sm" onClick={() => actions.setApplied(e.id, false)}>
              Restore
            </Button>
          ) : (
            <Button size="sm" variant={st?.review ? "primary" : "outline"} onClick={() => actions.setApplied(e.id, true)}>
              Remove
            </Button>
          )}
          {st?.review && !st.user && !st.applied && (
            <Button size="sm" variant="ghost" onClick={() => actions.setApplied(e.id, false)}>
              Keep it
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

function SettingsPanel({ preset, settings, timeline, actions }: { preset: Preset; settings: Partial<Settings>; timeline: Timeline; actions: Actions }) {
  const s = { ...timeline.settings, ...settings };
  const num = (k: keyof Settings, label: string, min: number, max: number, step: number, unit = "s") => (
    <label className="block">
      <span className="flex justify-between text-[13px] text-ink-2">
        {label}
        <span className="tnum text-muted">
          {unit === "ms" ? Math.round(Number(s[k])) : Number(s[k]).toFixed(2)}
          {unit}
        </span>
      </span>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={Number(s[k])}
        onChange={(e) => actions.setSettings({ [k]: Number(e.target.value) })}
        className="w-full accent-[var(--accent)]"
      />
    </label>
  );
  const bool = (k: keyof Settings, label: string) => (
    <label className="flex items-center justify-between text-[13px] text-ink-2">
      {label}
      <input type="checkbox" className="accent-[var(--accent)]" checked={Boolean(s[k])} onChange={(e) => actions.setSettings({ [k]: e.target.checked })} />
    </label>
  );
  return (
    <div className="space-y-4">
      <p className="text-sm text-muted">
        {preset === "custom" ? "Custom settings." : "Changing anything here switches to the Custom style, starting from your current one."} Pauses are only ever shortened, never
        lengthened, and playback speed is never changed.
      </p>
      <div className="space-y-3">
        {num("pause_word", "Pause inside a sentence", 0.05, 0.6, 0.01)}
        {num("pause_sentence", "Pause between sentences", 0.1, 1.2, 0.01)}
        {num("pause_paragraph", "Pause between paragraphs", 0.2, 2, 0.01)}
        {num("dramatic_max", "Longest dramatic pause", 0.2, 3, 0.05)}
        {num("min_silence", "Only shorten silences longer than", 0.15, 2, 0.01)}
        {num("crossfade_ms", "Crossfade at cuts", 0, 40, 1, "ms")}
        <label className="block">
          <span className="flex justify-between text-[13px] text-ink-2">
            Silence threshold
            <span className="tnum text-muted">{s.silence_threshold_db == null ? "automatic" : `${s.silence_threshold_db} dB above noise`}</span>
          </span>
          <input
            type="range"
            min={3}
            max={30}
            step={1}
            value={s.silence_threshold_db ?? 12}
            onChange={(e) => actions.setSettings({ silence_threshold_db: Number(e.target.value) })}
            className="w-full accent-[var(--accent)]"
          />
          {s.silence_threshold_db != null && (
            <button className="text-[12px] text-muted underline" onClick={() => actions.setSettings({ silence_threshold_db: null })}>
              Back to automatic
            </button>
          )}
        </label>
      </div>
      <label className="block text-[13px] text-ink-2">
        Retake detection
        <select
          value={s.retake_sensitivity}
          onChange={(e) => actions.setSettings({ retake_sensitivity: e.target.value as Settings["retake_sensitivity"] })}
          className="mt-1 block w-full rounded-md border border-line-strong bg-surface px-2 py-1.5 text-sm text-ink"
        >
          <option value="low">Cautious: remove only obvious retakes</option>
          <option value="medium">Balanced</option>
          <option value="high">Thorough: remove more, review more</option>
        </select>
      </label>
      <div className="space-y-2">
        {bool("remove_fillers", "Remove filler words (um, uh)")}
        {bool("remove_stutters", "Remove stutters and repeated words")}
        {bool("keep_breaths", "Keep breaths before sentences")}
      </div>
    </div>
  );
}

function ScriptPanel({ timeline, actions }: { timeline: Timeline; actions: Actions }) {
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [editing, setEditing] = useState(!timeline.script_coverage);
  const cov = timeline.script_coverage;
  const save = async () => {
    setBusy(true);
    setErr(null);
    try {
      await actions.saveScript(text, file);
      setEditing(false);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="space-y-3">
      {cov && !editing && (
        <>
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
            <span className="text-ink">{cov.counts.recorded} recorded</span>
            <span className="text-review">{cov.counts.partial} different wording</span>
            <span className="text-cut">{cov.counts.missing} missing</span>
          </div>
          {cov.counts.missing > 0 && (
            <p className="rounded-md bg-cut-soft px-3 py-2 text-[13px] text-cut">
              Some lines were never recorded. FinalTake can't create audio you didn't record, so you'll need to record these and add them in your video editor.
            </p>
          )}
          <ol className="space-y-1.5">
            {cov.lines.map((l) => (
              <li key={l.i}>
                <button
                  disabled={l.start == null}
                  onClick={() => l.start != null && actions.seek(l.start)}
                  className="w-full rounded-md border border-line px-2.5 py-1.5 text-left text-[13px] leading-snug hover:border-line-strong disabled:cursor-default"
                >
                  <span className={l.status === "recorded" ? "text-accent" : l.status === "partial" ? "text-review" : "text-cut"}>
                    {l.status === "recorded" ? "Recorded" : l.status === "partial" ? "Different wording" : "Missing"}
                    {l.out_of_order ? ", out of order" : ""}
                  </span>
                  <span className="mt-0.5 block text-ink">{l.text}</span>
                  {l.status === "partial" && l.missing_words.length > 0 && (
                    <span className="mt-0.5 block text-muted">Not said: {l.missing_words.join(" ")}</span>
                  )}
                </button>
              </li>
            ))}
          </ol>
          <Button size="sm" onClick={() => setEditing(true)}>
            Replace script
          </Button>
        </>
      )}
      {editing && (
        <>
          <p className="text-sm text-muted">
            Paste the script you meant to record. FinalTake will use it to choose the right take of each line, flag off-script talk, and list lines you didn't record.
          </p>
          <textarea
            rows={8}
            value={text}
            disabled={!!file}
            onChange={(e) => setText(e.target.value)}
            className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm text-ink placeholder:text-muted"
            placeholder="Paste your script"
          />
          <label className="block cursor-pointer text-[13px] text-muted underline underline-offset-4 hover:text-ink">
            <input type="file" accept=".txt,.md,.srt,.vtt" className="sr-only" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            {file ? file.name : "or upload .txt, .md or .srt"}
          </label>
          {err && <p className="text-[13px] text-cut">{err}</p>}
          <div className="flex gap-2">
            <Button variant="primary" size="sm" onClick={save} disabled={busy || (!text.trim() && !file)}>
              {busy ? <Spinner size={12} /> : null} Check against script
            </Button>
            {cov && (
              <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>
                Cancel
              </Button>
            )}
          </div>
        </>
      )}
    </div>
  );
}

export default function Details({ analysis, timeline, panel, preset, settings, selection, focusEdit, actions }: Props) {
  const words = analysis.transcript.words;
  const edits = analysis.edits;
  const focused = focusEdit ? edits.find((e) => e.id === focusEdit) : null;

  let title = "Overview";
  let body: React.ReactNode = null;

  const list = (items: Edit[], empty: string) =>
    items.length ? (
      <div className="space-y-2">
        {items.map((e) => (
          <EditCard key={e.id} e={e} analysis={analysis} timeline={timeline} actions={actions} active={e.id === focusEdit} />
        ))}
      </div>
    ) : (
      <p className="text-sm text-muted">{empty}</p>
    );

  if (panel.type === "review") {
    title = "Needs review";
    const items = edits.filter((e) => {
      const st = timeline.edit_status[e.id];
      return st && st.review && !st.applied && !st.user;
    });
    body = list(items, "Nothing left to review. Every uncertain edit has a decision.");
  } else if (panel.type === "category" && panel.category === "dead_spaces") {
    title = CATEGORY_LABEL.dead_spaces;
    const ps = timeline.pauses.filter((p) => p.original >= 0.5);
    body = ps.length ? (
      <ul className="space-y-1">
        {ps.map((p, i) => (
          <li key={i} className="flex items-center justify-between gap-2 rounded-md border border-line px-2.5 py-1.5 text-[13px]">
            <button className="tnum text-left text-ink-2 hover:text-ink" onClick={() => actions.seek(Math.max(0, p.start - 1))}>
              {fmt(p.start)} <span className="text-muted">{p.type} pause</span>
            </button>
            <span className="tnum text-muted">
              {p.original.toFixed(1)}s → {p.restored ? p.original.toFixed(1) : p.kept.toFixed(2)}s
            </span>
            {p.id && (
              <button className="text-[12px] text-ink-2 underline underline-offset-2" onClick={() => actions.toggleGap(p.id!, !p.restored)}>
                {p.restored ? "Shorten" : "Keep full"}
              </button>
            )}
          </li>
        ))}
      </ul>
    ) : (
      <p className="text-sm text-muted">No long pauses were shortened.</p>
    );
  } else if (panel.type === "category") {
    title = CATEGORY_LABEL[panel.category];
    body = list(edits.filter((e) => e.category === panel.category), "None found.");
  } else if (panel.type === "script") {
    title = "Script";
    body = <ScriptPanel timeline={timeline} actions={actions} />;
  } else if (panel.type === "settings") {
    title = "Fine-tune";
    body = <SettingsPanel preset={preset} settings={settings} timeline={timeline} actions={actions} />;
  } else {
    const saved = timeline.original_duration - timeline.edited_duration;
    body = (
      <div className="space-y-4 text-sm text-ink-2">
        <p>
          FinalTake removed <span className="tnum font-medium text-ink">{fmt(saved)}</span> from your {fmt(timeline.original_duration)} recording.
          {timeline.review_count > 0 ? ` ${timeline.review_count} edit${timeline.review_count > 1 ? "s" : ""} need${timeline.review_count > 1 ? "" : "s"} your decision.` : " Nothing needs review."}
        </p>
        <ul className="space-y-1.5 text-[13px]">
          <li><span className="text-cut line-through">Red strikethrough</span> was removed.</li>
          <li><span className="text-muted line-through">Grey strikethrough</span> is a removed filler or your own cut.</li>
          <li><span className="rounded bg-review-soft px-1 text-ink">Amber</span> is a suggestion waiting for review.</li>
        </ul>
        <div className="space-y-1 text-[13px] text-muted">
          <p><Kbd>Space</Kbd> play or pause, <Kbd>1</Kbd> <Kbd>2</Kbd> <Kbd>3</Kbd> original, automatic, your edit</p>
          <p><Kbd>Del</Kbd> remove selection, <Kbd>K</Kbd> keep selection, <Kbd>Esc</Kbd> clear</p>
          <p><Kbd>Ctrl/⌘ Z</Kbd> undo, <Kbd>Shift</Kbd> + <Kbd>Ctrl/⌘ Z</Kbd> redo, <Kbd>/</Kbd> search</p>
          <p><Kbd>←</Kbd> <Kbd>→</Kbd> skip 2 seconds, <Kbd>+</Kbd> <Kbd>−</Kbd> zoom</p>
        </div>
      </div>
    );
  }

  let selBlock: React.ReactNode = null;
  if (selection) {
    const [a, b] = selection;
    const removedAll = timeline.words.slice(a, b + 1).every((w) => w.removed);
    selBlock = (
      <div className="border-b border-line p-4">
        <div className="flex items-center justify-between text-sm">
          <span className="font-medium text-ink">
            {b - a + 1} word{b > a ? "s" : ""} selected
          </span>
          <span className="tnum text-[12px] text-muted">
            {fmt(words[a].start, true)}–{fmt(words[b].end, true)}
          </span>
        </div>
        <p className="mt-1 line-clamp-2 text-[13px] text-muted">{words.slice(a, b + 1).map((w) => w.text).join(" ")}</p>
        <div className="mt-2 flex flex-wrap gap-2">
          <Button size="sm" onClick={() => actions.play(words[a].start, words[b].end + 0.05)}>
            Play
          </Button>
          {removedAll ? (
            <Button size="sm" variant="primary" onClick={() => actions.setWords(selection, "keep")}>
              Restore
            </Button>
          ) : (
            <>
              <Button size="sm" onClick={() => actions.setWords(selection, "remove")}>
                Remove
              </Button>
              {timeline.words.slice(a, b + 1).some((w) => w.removed) && (
                <Button size="sm" onClick={() => actions.setWords(selection, "keep")}>
                  Restore
                </Button>
              )}
            </>
          )}
        </div>
      </div>
    );
  }

  return (
    <aside className="flex h-full flex-col overflow-hidden" aria-label="Details">
      {selBlock}
      {focused && panel.type !== "category" && panel.type !== "review" && (
        <div className="border-b border-line p-4">
          <EditCard e={focused} analysis={analysis} timeline={timeline} actions={actions} active />
        </div>
      )}
      <div className="flex-1 overflow-y-auto p-4">
        <h2 className="mb-3 text-sm font-semibold text-ink">{title}</h2>
        {body}
      </div>
    </aside>
  );
}
