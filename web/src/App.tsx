import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { useIndex, useLiveReport, useReport } from "./data";
import { AppProvider, initialSlug, TABS, useApp, type AppState } from "./state";
import type { Index } from "./types";
import { cx, Empty, Icon, Skeleton } from "./components/ui";
import Overview from "./screens/Overview";
import PageView from "./screens/PageView";
import Fixes from "./screens/Fixes";
import Runs from "./screens/Runs";
import AgentReady from "./screens/AgentReady";
import LoopView, { parseLoopHash } from "./screens/LoopView";

const SCREENS = { overview: Overview, page: PageView, fixes: Fixes, runs: Runs, ready: AgentReady };

/** Two visitors: one warm dot, one cool dot. */
export function Wordmark() {
  return (
    <span className="inline-flex items-center gap-2.5">
      <span aria-hidden="true" className="relative inline-flex h-3 w-5">
        <span className="absolute left-0 size-3 rounded-full bg-human" />
        <span className="absolute right-0 size-3 rounded-full bg-agent mix-blend-normal" />
      </span>
      <span className="text-[19px] font-[650] tracking-[-0.04em] text-fg">legible</span>
    </span>
  );
}

function StoreSwitcher() {
  const { index, slug, setSlug } = useApp();
  const { stores } = index;
  const selected = Math.max(0, stores.findIndex((s) => s.slug === slug));
  const store = stores[selected];
  const [active, setActive] = useState<number | null>(null);
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const id = useId();
  const open = active !== null;

  useEffect(() => setActive(null), [slug]);
  useEffect(() => {
    if (!open) return;
    const outside = (e: PointerEvent) => {
      if (e.target instanceof Node && !root.current?.contains(e.target)) setActive(null);
    };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);

  function choose(i: number) {
    const next = stores[i];
    if (!next) return;
    setActive(null);
    button.current?.focus({ preventScroll: true });
    if (next.slug !== slug) setSlug(next.slug);
  }

  function onKeyDown(e: KeyboardEvent<HTMLButtonElement>) {
    switch (e.key) {
      case "ArrowDown":
      case "ArrowUp": {
        e.preventDefault();
        const d = e.key === "ArrowDown" ? 1 : -1;
        setActive((c) => (c === null ? selected : (c + d + stores.length) % stores.length));
        break;
      }
      case "Home":
      case "End":
        e.preventDefault();
        setActive(e.key === "Home" ? 0 : stores.length - 1);
        break;
      case "Enter":
      case " ":
        e.preventDefault();
        if (active === null) setActive(selected);
        else choose(active);
        break;
      case "Escape":
        if (open) {
          e.preventDefault();
          setActive(null);
        }
        break;
      case "Tab":
        setActive(null);
        break;
    }
  }

  return (
    <div ref={root} className="relative min-w-0">
      <button
        ref={button}
        type="button"
        role="combobox"
        aria-label={`Store: ${store.name}, ${store.host}`}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        aria-activedescendant={active === null ? undefined : `${id}-${active}`}
        onKeyDown={onKeyDown}
        onBlur={() => setActive(null)}
        onClick={(e) => {
          e.currentTarget.focus({ preventScroll: true });
          setActive(open ? null : selected);
        }}
        className={cx(
          "inline-flex h-9 max-w-full items-center gap-2 rounded-full px-3 font-mono text-mono text-fg-2 transition-colors hover:bg-hover hover:text-fg",
          open && "bg-hover text-fg",
        )}
      >
        <span className="truncate">{store.host}</span>
        <Icon.chevron className={cx("shrink-0 transition-transform", open && "rotate-180")} />
      </button>
      {open && (
        <ul
          role="listbox"
          id={id}
          aria-label="Stores"
          onMouseDown={(e) => e.preventDefault()}
          className="fade-in absolute top-[calc(100%+8px)] left-0 z-50 w-80 rounded-[10px] bg-raise p-1.5 shadow-[0_20px_60px_rgba(0,0,0,.45)] ring-1 ring-line-2"
        >
          {stores.map((s, i) => (
            <li
              key={s.slug}
              id={`${id}-${i}`}
              role="option"
              aria-selected={i === selected}
              onPointerMove={() => active !== i && setActive(i)}
              onClick={() => choose(i)}
              className={cx("flex items-center justify-between gap-4 rounded-[7px] px-3 py-2.5", active === i && "bg-hover")}
            >
              <span className="min-w-0">
                <span className="block text-ui font-[550] text-fg">{s.name}</span>
                <span className="block truncate font-mono text-[12px] text-fg-3">{s.host}</span>
              </span>
              {i === selected && <Icon.check className="shrink-0 text-fg" />}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Navigation({ app }: { app?: AppState }) {
  return (
    <nav aria-label="Store report" className="no-scrollbar -mx-1 flex min-w-0 items-center gap-1 overflow-x-auto">
      {TABS.map(({ id, label }) => {
        const current = app?.tab === id;
        return app ? (
          <a
            key={id}
            href={`#/${app.slug}/${id}`}
            aria-current={current ? "page" : undefined}
            onClick={(e) => {
              if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
              e.preventDefault();
              app.go(id);
            }}
            className={cx(
              "inline-flex h-9 shrink-0 items-center rounded-full px-3.5 text-ui font-[500] whitespace-nowrap no-underline transition-colors",
              current ? "bg-fg text-bg" : "text-fg-2 hover:text-fg",
            )}
          >
            {label}
          </a>
        ) : (
          <span key={id} className="inline-flex h-9 shrink-0 items-center px-3.5 text-ui text-fg-3">
            {label}
          </span>
        );
      })}
    </nav>
  );
}

function ThemeToggle({ app }: { app?: AppState }) {
  const [dark0, setDark0] = useState(() => document.documentElement.classList.contains("dark"));
  const dark = app ? app.theme === "dark" : dark0;
  const label = dark ? "Switch to light theme" : "Switch to dark theme";
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={() => {
        if (app) return app.toggleTheme();
        const next = !dark0;
        document.documentElement.classList.toggle("dark", next);
        setDark0(next);
        try {
          localStorage.setItem("legible-theme", next ? "dark" : "light");
        } catch {
          /* storage unavailable */
        }
      }}
      className="grid size-9 shrink-0 place-items-center rounded-full text-fg-2 transition-colors hover:bg-hover hover:text-fg"
    >
      {dark ? <Icon.sun /> : <Icon.moon />}
    </button>
  );
}

function Frame({ app, children }: { app?: AppState; children: ReactNode }) {
  const [scrolled, setScrolled] = useState(false);
  useEffect(() => {
    const on = () => setScrolled(window.scrollY > 8);
    on();
    window.addEventListener("scroll", on, { passive: true });
    return () => window.removeEventListener("scroll", on);
  }, []);

  return (
    <div className="flex min-h-dvh flex-col">
      <button
        type="button"
        onClick={() => document.getElementById("main")?.focus()}
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-4 focus:z-[60] focus:rounded-full focus:bg-fg focus:px-4 focus:py-2 focus:text-bg"
      >
        Skip to content
      </button>
      <header
        className={cx(
          "sticky top-0 z-40 bg-bg/85 backdrop-blur-xl transition-shadow",
          scrolled && "shadow-[0_1px_0_var(--line)]",
        )}
      >
        <div className="shell flex h-16 items-center gap-3 lg:gap-5">
          <a
            href={app ? `#/${app.slug}/overview` : "#"}
            onClick={(e) => {
              if (!app) return;
              e.preventDefault();
              app.go("overview");
            }}
            className="shrink-0 no-underline"
            aria-label="Legible, overview"
          >
            <Wordmark />
          </a>
          <span aria-hidden="true" className="h-5 w-px shrink-0 bg-line-2" />
          {app ? <StoreSwitcher /> : <Skeleton className="h-4 w-40" />}
          <div className="ml-auto hidden md:block">
            <Navigation app={app} />
          </div>
          <a
            href="#/loop"
            className="inline-flex h-9 shrink-0 items-center rounded-full px-3.5 text-ui font-[500] whitespace-nowrap text-fg-2 no-underline ring-1 ring-line-2 transition-colors hover:text-fg"
          >
            Loop
          </a>
          <ThemeToggle app={app} />
        </div>
        <div className="shell pb-2 md:hidden">
          <Navigation app={app} />
        </div>
      </header>

      <main id="main" tabIndex={-1} className="min-w-0 flex-1 outline-none">
        {children}
      </main>

      <footer className="shell mt-32 pb-10">
        <div className="flex flex-col gap-3 border-t border-line pt-6 text-cap text-fg-3 md:flex-row md:justify-between md:gap-10">
          <p className="max-w-[80ch]">
            Legible predicts how an average viewer sees a page and measures what AI shoppers do in benchmark runs.
            Predictions are not measurements of your visitors. AI shoppers never pay: the store MCP returns
            checkout links.
          </p>
          <p className="shrink-0 font-mono text-mono">EEG/HACK 2026</p>
        </div>
      </footer>
    </div>
  );
}

function Loading() {
  return (
    <div role="status" aria-live="polite" className="shell pt-16">
      <span className="sr-only">Loading the store report</span>
      <Skeleton className="h-16 w-[min(36rem,80%)]" />
      <Skeleton className="mt-4 h-5 w-[min(28rem,70%)]" />
      <Skeleton className="mt-12 h-[420px] w-full" />
    </div>
  );
}

function LoadError({ message }: { message: string }) {
  return (
    <div role="alert" className="shell pt-16">
      <Empty title={message}>
        <button
          type="button"
          onClick={() => window.location.reload()}
          className="mt-2 inline-flex h-10 items-center rounded-full bg-fg px-5 text-ui font-[550] text-bg"
        >
          Reload
        </button>
      </Empty>
    </div>
  );
}

function Workspace() {
  const app = useApp();
  const { slug, report, reportError, tab, setFixId, setFocus, setRunIds } = app;
  const prev = useRef(slug);
  const Screen = SCREENS[tab];

  useLayoutEffect(() => {
    if (prev.current === slug) return;
    prev.current = slug;
    setFixId(null);
    setFocus(null);
    setRunIds(null);
    window.scrollTo({ top: 0 });
  }, [slug, setFixId, setFocus, setRunIds]);

  return (
    <Frame app={app}>
      {reportError !== null ? (
        <LoadError message="This store’s report didn’t load." />
      ) : report?.store.slug !== slug ? (
        <Loading />
      ) : (
        <Screen key={slug} />
      )}
    </Frame>
  );
}

function IndexedApp({ index }: { index: Index }) {
  const [slug, setSlugRaw] = useState(() => initialSlug(index));
  const staticReport = useReport(slug);
  const live = useLiveReport();
  const [requested, setRequested] = useState(slug);
  useEffect(() => setRequested(slug), [slug]);
  // Live mode: when a WebSocket is connected and has a report, prefer it over static JSON
  const report = live.connected && live.report ? live.report
    : staticReport.data?.store.slug === slug ? staticReport.data : null;
  const reportError = live.connected ? live.error
    : requested === slug ? staticReport.error : null;
  return (
    <AppProvider index={index} report={report} reportError={reportError} slug={slug} setSlugRaw={setSlugRaw}>
      <Workspace />
    </AppProvider>
  );
}

/** #/loop... is the optimization-loop viewer; everything else is the store report. */
function useLoopRoute() {
  const [route, setRoute] = useState(() => parseLoopHash(window.location.hash));
  useEffect(() => {
    const on = () => setRoute(parseLoopHash(window.location.hash));
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return route;
}

function LoopHeader() {
  return (
    <>
      <a href="#/" className="shrink-0 no-underline" aria-label="Legible, store report">
        <Wordmark />
      </a>
    </>
  );
}

export default function App() {
  const loop = useLoopRoute();
  if (loop) return <LoopView key={loop.name ?? ""} name={loop.name} params={loop.params} header={<LoopHeader />} />;
  return <StoreApp />;
}

function StoreApp() {
  const { data: index, error } = useIndex();
  if (error !== null)
    return (
      <Frame>
        <LoadError message="The store list didn’t load." />
      </Frame>
    );
  if (!index)
    return (
      <Frame>
        <Loading />
      </Frame>
    );
  if (!index.stores.length)
    return (
      <Frame>
        <div className="shell pt-16">
          <Empty title="No store reports yet." />
        </div>
      </Frame>
    );
  return <IndexedApp index={index} />;
}
