import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Button, Logo, Spinner, ThemeToggle } from "../components/ui";
import Editor from "../editor/Editor";
import { api, recent, type ProjectInfo } from "../lib/api";
import { fmt } from "../lib/time";

function Processing({ info, onCancel }: { info: ProjectInfo; onCancel: () => void }) {
  const job = info.job;
  const [now, setNow] = useState(Date.now() / 1000);
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now() / 1000), 500);
    return () => clearInterval(t);
  }, []);
  const failed = job.state === "error" || job.state === "cancelled";
  const histBy = Object.fromEntries((job.history || []).map((h) => [h.key, h]));
  return (
    <div className="mx-auto max-w-lg px-5 pt-16 pb-10">
      <h1 className="text-2xl font-semibold tracking-tight">{failed ? (job.state === "cancelled" ? "Processing cancelled" : "This recording couldn't be processed") : "Cleaning your voiceover"}</h1>
      <p className="mt-1 truncate text-sm text-muted">
        {info.project.name}
        {info.project.duration ? `, ${fmt(info.project.duration)}` : ""}
      </p>

      {failed ? (
        <div className="mt-6 space-y-4">
          <p role="alert" className="rounded-md bg-cut-soft px-3 py-2 text-sm text-cut">{job.error}</p>
          <div className="flex gap-2">
            <Link to="/"><Button variant="primary">Upload another file</Button></Link>
          </div>
        </div>
      ) : (
        <>
          <ol className="mt-8 space-y-0.5" aria-live="polite">
            {job.stages.map((s, i) => {
              const done = i < job.stage_index;
              const active = i === job.stage_index && job.state === "running";
              const h = histBy[s.key];
              return (
                <li key={s.key} className={`flex items-center gap-3 rounded-md px-3 py-2 ${active ? "bg-surface shadow-[0_0_0_1px_var(--line)]" : ""}`}>
                  <span className={`grid size-5 shrink-0 place-items-center rounded-full ${done ? "bg-accent text-accent-ink" : active ? "text-ink" : "border border-line-strong"}`} aria-hidden>
                    {done ? (
                      <svg width="10" height="10" viewBox="0 0 12 12"><path d="M2 6.5l2.5 2.5L10 3.5" stroke="currentColor" strokeWidth="2" fill="none" /></svg>
                    ) : active ? (
                      <Spinner size={16} />
                    ) : null}
                  </span>
                  <span className={`flex-1 text-sm ${done || active ? "text-ink" : "text-muted"}`}>
                    {s.label}
                    <span className="sr-only">{done ? " (done)" : active ? " (in progress)" : ""}</span>
                  </span>
                  <span className="tnum text-[12px] text-muted">
                    {active && job.progress != null && job.progress > 0 ? `${Math.round(job.progress * 100)}%` : ""}
                    {done && h?.end ? `${(h.end - h.start).toFixed(1)}s` : active && h ? `${Math.max(0, now - h.start).toFixed(0)}s` : ""}
                  </span>
                </li>
              );
            })}
          </ol>
          <div className="mt-4 h-1 overflow-hidden rounded-full bg-sunken" aria-hidden>
            {job.progress != null && job.stage === "transcribe" ? (
              <div className="h-full rounded-full bg-accent transition-[width]" style={{ width: `${Math.round(job.progress * 100)}%` }} />
            ) : (
              <div className="h-full w-1/3 animate-[ft-indet_1.4s_ease-in-out_infinite] rounded-full bg-accent" />
            )}
          </div>
          <p className="mt-4 text-sm text-muted">
            Transcription takes the longest, roughly a third to a full real-time length on a laptop CPU. You can leave this page and come back; the project is saved.
          </p>
          <Button className="mt-6" variant="ghost" onClick={onCancel}>Cancel processing</Button>
        </>
      )}
      <style>{`@keyframes ft-indet{0%{transform:translateX(-100%)}100%{transform:translateX(300%)}}`}</style>
    </div>
  );
}

export default function ProjectPage() {
  const { id = "" } = useParams();
  const nav = useNavigate();
  const [info, setInfo] = useState<ProjectInfo | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const i = await api.project(id);
        if (!alive) return;
        setInfo(i);
        recent.add({ id, name: i.project.name, at: i.project.created_at * 1000 });
        if (i.job.state === "running" || i.job.state === "queued") timer = setTimeout(poll, 600);
      } catch (e) {
        if (!alive) return;
        setError((e as Error).message);
        if ((e as { status?: number }).status === 404) recent.remove(id);
      }
    };
    poll();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [id]);

  if (error)
    return (
      <div className="grid h-full place-items-center p-6 text-center">
        <div>
          <p className="text-ink">{error}</p>
          <Link to="/"><Button className="mt-4" variant="primary">Back to upload</Button></Link>
        </div>
      </div>
    );
  if (!info)
    return (
      <div className="grid h-full place-items-center text-muted">
        <span className="flex items-center gap-2"><Spinner /> Loading project</span>
      </div>
    );
  if (info.job.state === "done") return <Editor info={info} />;
  return (
    <div className="min-h-full">
      <header className="mx-auto flex max-w-6xl items-center justify-between px-5 py-4 sm:px-8">
        <Logo />
        <ThemeToggle />
      </header>
      <Processing
        info={info}
        onCancel={async () => {
          await api.cancel(id).catch(() => undefined);
          setTimeout(() => api.project(id).then(setInfo).catch(() => nav("/")), 800);
        }}
      />
    </div>
  );
}
