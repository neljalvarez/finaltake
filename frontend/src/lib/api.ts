// Typed client for the FinalTake backend.

export type Word = { i: number; text: string; start: number; end: number; prob: number };

export type Attempt = { start: number; end: number; complete: boolean; text: string };

export type Edit = {
  id: string;
  kind: "retake" | "stutter" | "filler" | "commentary" | "off_script";
  category: Category;
  confidence: number;
  reason: string;
  signals: string[];
  span?: [number, number];
  attempts?: Attempt[];
  default_take?: number;
  range?: [number, number];
};

export type Category = "repeated_takes" | "false_starts" | "stutters" | "filler_words" | "commentary" | "dead_spaces";

export type Analysis = {
  duration: number;
  channels: number;
  transcript: { words: Word[]; language: string; engine: string; model: string; punctuated: boolean; notes: string[] };
  edits: Edit[];
  script: { sentences: { i: number; text: string; paragraph: number }[] } | null;
  pacing: { median_gap: number; long_gaps: number; speech_rate_wpm: number };
};

export type EditState = {
  edits: Record<string, { applied: boolean }>;
  takes: Record<string, number>;
  words: Record<string, "keep" | "remove">;
  gaps: Record<string, "keep">;
  bypass: boolean;
};

export type Settings = {
  pause_word: number;
  pause_sentence: number;
  pause_paragraph: number;
  dramatic_max: number;
  min_silence: number;
  retake_sensitivity: "low" | "medium" | "high";
  remove_fillers: boolean;
  remove_stutters: boolean;
  keep_breaths: boolean;
  crossfade_ms: number;
  silence_threshold_db: number | null;
  paragraph_gap: number;
};

export type Preset = "natural" | "youtube" | "fast" | "custom";

export type Segment = { src_start: number; src_end: number; out_start: number; out_end: number; xfade_in: number };

export type Pause = {
  id: string | null;
  type: string;
  start: number;
  end: number;
  original: number;
  kept: number;
  restored: boolean;
};

export type CoverageLine = {
  i: number;
  text: string;
  status: "recorded" | "partial" | "missing";
  score: number;
  spoken: string;
  start: number | null;
  missing_words: string[];
  different_words: string[];
  out_of_order: boolean;
};

export type Timeline = {
  settings: Settings & { preset: Preset };
  original_duration: number;
  edited_duration: number;
  segments: Segment[];
  words: { i: number; removed: boolean; source: string | null; out_start?: number; out_end?: number }[];
  edit_status: Record<string, { applied: boolean; auto: boolean; review: boolean; user: boolean; take?: number }>;
  pauses: Pause[];
  cuts: { start: number; end: number; categories: string[]; edit_ids: string[] }[];
  stats: Record<string, { count: number; seconds: number }>;
  review_count: number;
  script_coverage?: { lines: CoverageLine[]; counts: Record<string, number>; coverage_pct: number };
};

export type Job = {
  state: "queued" | "running" | "done" | "error" | "cancelled";
  stage: string | null;
  stage_index: number;
  progress: number | null;
  stages: { key: string; label: string }[];
  error: string | null;
  history: { key: string; start: number; end: number | null }[];
};

export type ProjectInfo = {
  project: { id: string; name: string; size: number; created_at: number; preset: Preset; duration?: number; script_name?: string | null };
  job: Job;
  has_script: boolean;
};

export type Health = {
  ok: boolean;
  engines: { configured: string; faster_whisper: boolean; pocketsphinx: boolean; whisper_model: string };
  limits: { max_upload_mb: number; max_duration_min: number; retention_hours: number };
  formats: string[];
  presets: Record<Preset, Settings>;
};

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  let r: Response;
  try {
    r = await fetch(path, init);
  } catch {
    throw new ApiError(0, "Can't reach the FinalTake server. Check that the backend is running.");
  }
  if (!r.ok) {
    let msg = `Request failed (${r.status})`;
    try {
      const j = await r.json();
      if (typeof j.detail === "string") msg = j.detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(r.status, msg);
  }
  return r.json() as Promise<T>;
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const emptyState = (): EditState => ({ edits: {}, takes: {}, words: {}, gaps: {}, bypass: false });

export const api = {
  health: () => req<Health>("/api/health"),
  project: (id: string) => req<ProjectInfo>(`/api/projects/${id}`),
  analysis: (id: string) => req<Analysis>(`/api/projects/${id}/analysis`),
  peaks: (id: string) => req<{ per_second: number; data: number[]; duration: number }>(`/api/projects/${id}/peaks`),
  previewUrl: (id: string) => `/api/projects/${id}/audio/preview`,
  timeline: (id: string, preset: Preset, settings: Partial<Settings>, state: EditState) =>
    req<Timeline>(`/api/projects/${id}/timeline`, json({ preset, settings, state })),
  getState: (id: string) => req<{ preset: Preset; settings: Partial<Settings>; state: Partial<EditState> }>(`/api/projects/${id}/state`),
  saveState: (id: string, preset: Preset, settings: Partial<Settings>, state: EditState) =>
    req<{ saved: boolean }>(`/api/projects/${id}/state`, { ...json({ preset, settings, state }), method: "PUT" }),
  cancel: (id: string) => req<{ cancelled: boolean }>(`/api/projects/${id}/cancel`, { method: "POST" }),
  remove: (id: string) => req<{ deleted: boolean }>(`/api/projects/${id}`, { method: "DELETE" }),
  setScript: (id: string, text: string, file?: File | null) => {
    const fd = new FormData();
    if (file) fd.append("script_file", file);
    else fd.append("script_text", text);
    return req<Analysis>(`/api/projects/${id}/script`, { method: "POST", body: fd });
  },
  export: (id: string, body: Record<string, unknown>) =>
    req<{ file: string; url: string; duration?: number }>(`/api/projects/${id}/export`, json(body)),
};

/** Upload with real progress (fetch can't report upload progress). */
export function upload(
  file: File,
  opts: { preset: Preset; scriptText?: string; scriptFile?: File | null },
  onProgress: (p: number) => void,
): { promise: Promise<{ id: string }>; abort: () => void } {
  const xhr = new XMLHttpRequest();
  const promise = new Promise<{ id: string }>((resolve, reject) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("preset", opts.preset);
    if (opts.scriptFile) fd.append("script_file", opts.scriptFile);
    else if (opts.scriptText?.trim()) fd.append("script_text", opts.scriptText);
    xhr.open("POST", "/api/projects");
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onload = () => {
      let body: { id?: string; detail?: string } = {};
      try {
        body = JSON.parse(xhr.responseText);
      } catch {
        /* ignore */
      }
      if (xhr.status >= 200 && xhr.status < 300 && body.id) resolve({ id: body.id });
      else reject(new ApiError(xhr.status, body.detail || `Upload failed (${xhr.status})`));
    };
    xhr.onerror = () => reject(new ApiError(0, "Upload failed. Check your connection and that the server is running."));
    xhr.onabort = () => reject(new ApiError(0, "Upload cancelled."));
    xhr.send(fd);
  });
  return { promise, abort: () => xhr.abort() };
}

// Recent projects are remembered only in this browser.
const RECENT = "ft-recent";
export type Recent = { id: string; name: string; at: number };
export const recent = {
  list(): Recent[] {
    try {
      return JSON.parse(localStorage.getItem(RECENT) || "[]");
    } catch {
      return [];
    }
  },
  add(r: Recent) {
    const l = [r, ...recent.list().filter((x) => x.id !== r.id)].slice(0, 8);
    try {
      localStorage.setItem(RECENT, JSON.stringify(l));
    } catch {
      /* storage unavailable */
    }
  },
  remove(id: string) {
    try {
      localStorage.setItem(RECENT, JSON.stringify(recent.list().filter((x) => x.id !== id)));
    } catch {
      /* storage unavailable */
    }
  },
};
