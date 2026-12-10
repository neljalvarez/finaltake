import { Button, CATEGORY_LABEL } from "../components/ui";
import type { Analysis, Preset, Timeline } from "../lib/api";
import { fmtDelta } from "../lib/time";

export type Panel =
  | { type: "overview" }
  | { type: "category"; category: string }
  | { type: "review" }
  | { type: "script" }
  | { type: "settings" };

const ORDER = ["repeated_takes", "false_starts", "dead_spaces", "filler_words", "stutters", "commentary"];
const PRESETS: { id: Preset; label: string }[] = [
  { id: "natural", label: "Natural" },
  { id: "youtube", label: "YouTube" },
  { id: "fast", label: "Fast" },
  { id: "custom", label: "Custom" },
];

type Props = {
  analysis: Analysis;
  timeline: Timeline;
  preset: Preset;
  bypass: boolean;
  panel: Panel;
  setPanel: (p: Panel) => void;
  onPreset: (p: Preset) => void;
  onBypass: (b: boolean) => void;
  onDelete: () => void;
};

export default function Sidebar({ analysis, timeline, preset, bypass, panel, setPanel, onPreset, onBypass, onDelete }: Props) {
  const counts = (cat: string) => {
    const n = analysis.edits.filter((e) => e.category === cat).length;
    const applied = timeline.stats[cat]?.count ?? 0;
    return { n: cat === "dead_spaces" ? timeline.pauses.length : n, applied, seconds: timeline.stats[cat]?.seconds ?? 0 };
  };
  const cov = timeline.script_coverage;
  const item = (active: boolean) =>
    `flex w-full items-center justify-between gap-2 rounded-md px-2.5 py-1.5 text-left text-sm ${active ? "bg-sunken text-ink" : "text-ink-2 hover:bg-sunken hover:text-ink"}`;

  return (
    <aside className="flex h-full flex-col gap-6 overflow-y-auto p-4" aria-label="Edit summary">
      <section>
        <h2 className="mb-2 text-sm font-semibold text-ink">Editing style</h2>
        <div className="grid grid-cols-2 gap-0.5 rounded-lg bg-sunken p-0.5" role="radiogroup" aria-label="Editing style">
          {PRESETS.map((p) => (
            <button
              key={p.id}
              role="radio"
              aria-checked={preset === p.id}
              onClick={() => (p.id === "custom" ? (onPreset("custom"), setPanel({ type: "settings" })) : onPreset(p.id))}
              className={`rounded-md px-1 py-1 text-[13px] font-medium ${preset === p.id ? "bg-surface text-ink shadow-[0_0_0_1px_var(--line)]" : "text-muted hover:text-ink"}`}
            >
              {p.label}
            </button>
          ))}
        </div>
        <button onClick={() => setPanel({ type: "settings" })} className="mt-2 text-[13px] text-muted underline-offset-4 hover:text-ink hover:underline">
          Fine-tune pauses and detection
        </button>
      </section>

      <section>
        <h2 className="mb-1 text-sm font-semibold text-ink">Automatic edits</h2>
        <ul className="space-y-0.5">
          <li>
            <button className={item(panel.type === "review")} onClick={() => setPanel({ type: "review" })}>
              <span className="flex items-center gap-2">
                <span className="size-2 rounded-full bg-review" aria-hidden />
                Needs review
              </span>
              <span className="tnum text-muted">{timeline.review_count}</span>
            </button>
          </li>
          {ORDER.map((cat) => {
            const c = counts(cat);
            const active = panel.type === "category" && panel.category === cat;
            return (
              <li key={cat}>
                <button className={item(active)} onClick={() => setPanel({ type: "category", category: cat })} disabled={c.n === 0}>
                  <span className={c.n === 0 ? "text-muted" : ""}>{CATEGORY_LABEL[cat]}</span>
                  <span className="tnum text-muted">
                    {c.n === 0 ? "none" : (
                      <>
                        {c.applied}
                        {c.seconds >= 0.1 ? <span className="ml-1.5 text-[12px]">−{fmtDelta(c.seconds)}</span> : null}
                      </>
                    )}
                  </span>
                </button>
              </li>
            );
          })}
          {(timeline.stats.manual?.seconds ?? 0) > 0 && (
            <li className="flex items-center justify-between px-2.5 py-1.5 text-sm text-ink-2">
              <span>Your cuts</span>
              <span className="tnum text-[12px] text-muted">−{fmtDelta(timeline.stats.manual.seconds)}</span>
            </li>
          )}
        </ul>
      </section>

      <section>
        <h2 className="mb-1 text-sm font-semibold text-ink">Script</h2>
        <button className={item(panel.type === "script")} onClick={() => setPanel({ type: "script" })}>
          {cov ? (
            <>
              <span>Coverage</span>
              <span className="tnum text-muted">
                {cov.coverage_pct}%{cov.counts.missing ? <span className="ml-1.5 text-cut">{cov.counts.missing} missing</span> : null}
              </span>
            </>
          ) : (
            <span>Add your script to check every line</span>
          )}
        </button>
      </section>

      <section className="mt-auto space-y-2 border-t border-line pt-4">
        <label className="flex cursor-pointer items-start gap-2 text-sm text-ink-2">
          <input type="checkbox" className="mt-1 accent-[var(--accent)]" checked={bypass} onChange={(e) => onBypass(e.target.checked)} />
          <span>
            Restore everything
            <span className="block text-[12px] text-muted">Turns every edit off. You can undo this.</span>
          </span>
        </label>
        <p className="text-[12px] leading-snug text-muted">
          Transcribed with {analysis.transcript.engine === "faster-whisper" ? `Whisper (${analysis.transcript.model})` : analysis.transcript.engine}.{" "}
          {analysis.transcript.notes[0] ?? ""}
        </p>
        <Button variant="danger" size="sm" onClick={onDelete}>
          Delete project
        </Button>
      </section>
    </aside>
  );
}
