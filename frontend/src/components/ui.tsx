import { useEffect, useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import { Link } from "react-router-dom";

export function Logo({ small = false }: { small?: boolean }) {
  return (
    <Link to="/" className="flex items-center gap-2 font-semibold tracking-tight text-ink" aria-label="FinalTake home">
      <svg width={small ? 20 : 22} height={small ? 20 : 22} viewBox="0 0 32 32" aria-hidden>
        <rect width="32" height="32" rx="7" fill="var(--accent)" />
        <g fill="var(--accent-ink)">
          <rect x="7" y="13" width="2.6" height="6" rx="1.3" />
          <rect x="11.5" y="9" width="2.6" height="14" rx="1.3" />
          <rect x="16" y="11.5" width="2.6" height="9" rx="1.3" opacity=".35" />
          <rect x="20.5" y="7" width="2.6" height="18" rx="1.3" />
        </g>
      </svg>
      <span className={small ? "text-[15px]" : "text-[17px]"}>FinalTake</span>
    </Link>
  );
}

export function ThemeToggle() {
  const [dark, setDark] = useState(() => document.documentElement.classList.contains("dark"));
  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    try {
      localStorage.setItem("ft-theme", dark ? "dark" : "light");
    } catch {
      /* ignore */
    }
  }, [dark]);
  return (
    <button
      onClick={() => setDark((d) => !d)}
      className="grid size-8 place-items-center rounded-md text-muted hover:bg-sunken hover:text-ink"
      aria-label={dark ? "Switch to light mode" : "Switch to dark mode"}
      title={dark ? "Light mode" : "Dark mode"}
    >
      {dark ? (
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
          <circle cx="12" cy="12" r="4" />
          <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
        </svg>
      ) : (
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
          <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" />
        </svg>
      )}
    </button>
  );
}

type BtnProps = ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "ghost" | "outline" | "danger"; size?: "sm" | "md" | "lg" };

export function Button({ variant = "outline", size = "md", className = "", ...p }: BtnProps) {
  const v = {
    primary: "bg-accent text-accent-ink hover:brightness-110 disabled:opacity-50",
    ghost: "text-ink-2 hover:bg-sunken hover:text-ink disabled:opacity-40",
    outline: "border border-line-strong bg-surface text-ink hover:bg-sunken disabled:opacity-40",
    danger: "border border-line-strong bg-surface text-cut hover:bg-cut-soft disabled:opacity-40",
  }[variant];
  const s = { sm: "h-7 px-2.5 text-[13px]", md: "h-9 px-3.5 text-sm", lg: "h-12 px-6 text-[15px]" }[size];
  return (
    <button
      {...p}
      className={`inline-flex items-center justify-center gap-1.5 rounded-md font-medium whitespace-nowrap transition-[filter,background-color] disabled:cursor-not-allowed ${v} ${s} ${className}`}
    />
  );
}

export function Kbd({ children }: { children: ReactNode }) {
  return <kbd className="rounded border font-sans border-line bg-sunken px-1 text-[11px] text-muted">{children}</kbd>;
}

export function Spinner({ size = 16 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" className="animate-spin" aria-hidden>
      <circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" strokeOpacity=".2" strokeWidth="3" />
      <path d="M21 12a9 9 0 0 0-9-9" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
    </svg>
  );
}

export const CATEGORY_LABEL: Record<string, string> = {
  repeated_takes: "Repeated takes",
  false_starts: "False starts",
  stutters: "Stutters",
  filler_words: "Filler words",
  commentary: "Recording commentary",
  dead_spaces: "Dead space",
  manual: "Your cuts",
};
