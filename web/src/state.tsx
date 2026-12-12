// App-wide state: which store, which tab, and the cross-screen selections (a fix pinned on the page view,
// runs picked from a click). Hash-routed so a tab/store survives reloads and can be linked in a demo:
//   #/<store-slug>/<tab>
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import type { Index, Report } from "./types";

export type Tab = "overview" | "page" | "fixes" | "runs" | "ready";
export const TABS: { id: Tab; label: string }[] = [
  { id: "overview", label: "Overview" },
  { id: "page", label: "Page view" },
  { id: "fixes", label: "Fixes" },
  { id: "runs", label: "Agent runs" },
  { id: "ready", label: "Agent-ready" },
];

/** What the page viewer should bring into view and pin. Coordinates are source-page px (1280-wide capture). */
export type PageFocus =
  | { kind: "fix"; fixId: string }
  | { kind: "click"; index: number }
  | { kind: "y"; y: number }
  | null;

export interface AppState {
  index: Index;
  report: Report | null; // null while the selected store's report loads
  reportError: string | null;
  slug: string;
  setSlug: (slug: string) => void;
  tab: Tab;
  go: (tab: Tab) => void;
  /** Fix selected on the Fixes screen (also pinned on the page view when focus.kind === "fix"). */
  fixId: string | null;
  setFixId: (id: string | null) => void;
  focus: PageFocus;
  setFocus: (f: PageFocus) => void;
  /** Run ids to show on the Agent runs screen (from "View matching runs"); null = all runs. */
  runIds: string[] | null;
  setRunIds: (ids: string[] | null) => void;
  theme: "dark" | "light";
  toggleTheme: () => void;
  /** True on the first render of each store's report, so numbers animate once per store load. */
  firstView: boolean;
}

const Ctx = createContext<AppState | null>(null);
export const useApp = () => {
  const v = useContext(Ctx);
  if (!v) throw new Error("useApp outside <AppProvider>");
  return v;
};

function parseHash(stores: string[]): { slug: string; tab: Tab } {
  const [, s, t] = window.location.hash.split("/");
  const slug = stores.includes(s) ? s : stores[0];
  const tab = (TABS.find((x) => x.id === t)?.id ?? "overview") as Tab;
  return { slug, tab };
}

export function AppProvider({ index, report, reportError, slug, setSlugRaw, children }: {
  index: Index; report: Report | null; reportError: string | null; slug: string;
  setSlugRaw: (s: string) => void; children: ReactNode;
}) {
  const slugs = index.stores.map((s) => s.slug);
  const [tab, setTab] = useState<Tab>(() => parseHash(slugs).tab);
  const [fixId, setFixId] = useState<string | null>(null);
  const [focus, setFocus] = useState<PageFocus>(null);
  const [runIds, setRunIds] = useState<string[] | null>(null);
  const [theme, setTheme] = useState<"dark" | "light">(
    () => (document.documentElement.classList.contains("dark") ? "dark" : "light"));
  const [seen] = useState(() => new Set<string>());
  const firstView = !!report && !seen.has(report.store.slug);
  useEffect(() => { if (report) seen.add(report.store.slug); }, [report, seen]);

  useEffect(() => {
    const want = `#/${slug}/${tab}`;
    if (window.location.hash !== want) history.replaceState(null, "", want);
  }, [slug, tab]);
  useEffect(() => {
    const on = () => { const h = parseHash(slugs); setTab(h.tab); if (h.slug !== slug) setSlugRaw(h.slug); };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, [slugs, slug, setSlugRaw]);

  const setSlug = useCallback((s: string) => {
    // store change: clear every store-specific selection before the new report renders
    setFixId(null); setFocus(null); setRunIds(null); setSlugRaw(s);
  }, [setSlugRaw]);
  const go = useCallback((t: Tab) => { setTab(t); window.scrollTo({ top: 0 }); }, []);
  const toggleTheme = useCallback(() => {
    setTheme((t) => {
      const next = t === "dark" ? "light" : "dark";
      document.documentElement.classList.toggle("dark", next === "dark");
      try { localStorage.setItem("legible-theme", next); } catch { /* private mode */ }
      return next;
    });
  }, []);

  const value = useMemo<AppState>(() => ({
    index, report, reportError, slug, setSlug, tab, go, fixId, setFixId, focus, setFocus, runIds, setRunIds,
    theme, toggleTheme, firstView,
  }), [index, report, reportError, slug, setSlug, tab, go, fixId, focus, runIds, theme, toggleTheme, firstView]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export const initialSlug = (index: Index) => parseHash(index.stores.map((s) => s.slug)).slug;
