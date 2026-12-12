import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { useIndex, useReport } from "./data";
import {
  AppProvider,
  initialSlug,
  TABS,
  useApp,
  type AppState,
} from "./state";
import type { Index } from "./types";
import LegibleMark from "./components/LegibleMark";
import { cx, Empty, Icon, Skeleton } from "./components/ui";
import Overview from "./screens/Overview";
import PageView from "./screens/PageView";
import Fixes from "./screens/Fixes";
import Runs from "./screens/Runs";
import AgentReady from "./screens/AgentReady";

const SCREENS = {
  overview: Overview,
  page: PageView,
  fixes: Fixes,
  runs: Runs,
  ready: AgentReady,
};

function StoreSwitcher() {
  const { index, slug, setSlug } = useApp();
  const { stores } = index;
  const selected = Math.max(0, stores.findIndex((store) => store.slug === slug));
  const store = stores[selected];
  const [active, setActive] = useState<number | null>(null);
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const id = useId();
  const open = active !== null;

  useEffect(() => {
    setActive(null);
  }, [slug]);

  useEffect(() => {
    if (!open) return;

    function outside(event: PointerEvent) {
      if (event.target instanceof Node && !root.current?.contains(event.target)) {
        setActive(null);
      }
    }

    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);

  useLayoutEffect(() => {
    if (active === null) return;

    const menu = list.current;
    const option = menu?.children[active];

    if (!menu || !(option instanceof HTMLElement)) return;

    const top = option.offsetTop;
    const bottom = top + option.offsetHeight;

    if (top < menu.scrollTop) menu.scrollTop = top;
    else if (bottom > menu.scrollTop + menu.clientHeight) {
      menu.scrollTop = bottom - menu.clientHeight;
    }
  }, [active]);

  function choose(position: number) {
    const next = stores[position];
    if (!next) return;

    setActive(null);
    button.current?.focus({ preventScroll: true });

    if (next.slug !== slug) setSlug(next.slug);
  }

  function onKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    switch (event.key) {
      case "ArrowDown":
      case "ArrowUp": {
        event.preventDefault();
        const direction = event.key === "ArrowDown" ? 1 : -1;
        setActive((current) =>
          current === null
            ? selected
            : (current + direction + stores.length) % stores.length,
        );
        break;
      }
      case "Home":
      case "End":
        event.preventDefault();
        setActive(event.key === "Home" ? 0 : stores.length - 1);
        break;
      case "Enter":
      case " ":
        event.preventDefault();
        if (active === null) setActive(selected);
        else choose(active);
        break;
      case "Escape":
        if (open) {
          event.preventDefault();
          event.stopPropagation();
          setActive(null);
        }
        break;
      case "Tab":
        setActive(null);
        break;
      default:
        if (
          event.key.length === 1 &&
          !event.altKey &&
          !event.ctrlKey &&
          !event.metaKey
        ) {
          const character = event.key.toLocaleLowerCase();
          const start = active ?? selected;
          for (let offset = 1; offset <= stores.length; offset += 1) {
            const position = (start + offset) % stores.length;
            if (stores[position].name.toLocaleLowerCase().startsWith(character)) {
              event.preventDefault();
              setActive(position);
              break;
            }
          }
        }
    }
  }

  return (
    <div ref={root} className="min-w-0 lg:relative lg:max-w-72">
      <button
        ref={button}
        type="button"
        role="combobox"
        aria-label={`Store: ${store.name}, ${store.host}`}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        aria-activedescendant={active === null ? undefined : `${id}-${active}`}
        title={store.host}
        onKeyDown={onKeyDown}
        onBlur={() => setActive(null)}
        onClick={(event) => {
          event.currentTarget.focus({ preventScroll: true });
          setActive(open ? null : selected);
        }}
        className={cx(
          "inline-flex h-9 max-w-full items-center gap-2 rounded-control px-2",
          "text-control font-[600] text-ink transition-colors duration-120",
          "hover:bg-hover lg:h-10 lg:gap-4 lg:px-3 lg:text-body",
          open && "bg-hover",
        )}
      >
        <span className="truncate">{store.name}</span>
        <Icon.chevron
          className={cx(
            "text-ink-2 transition-transform duration-160 ease-snap",
            open && "rotate-180",
          )}
        />
      </button>

      {open && (
        <ul
          ref={list}
          role="listbox"
          id={id}
          aria-label="Stores"
          onMouseDown={(event) => event.preventDefault()}
          className={cx(
            "absolute inset-x-6 top-10 z-50 max-h-[min(24rem,calc(100dvh-6rem))]",
            "overflow-y-auto overscroll-contain rounded-surface border border-line",
            "bg-surface p-1.5 shadow-xl shadow-black/10",
            "lg:inset-x-auto lg:top-[calc(100%+8px)] lg:left-0 lg:w-80",
          )}
        >
          {stores.map((item, position) => (
            <li
              key={item.slug}
              id={`${id}-${position}`}
              role="option"
              aria-selected={position === selected}
              onPointerMove={(event) => {
                if (event.pointerType !== "touch" && active !== position) {
                  setActive(position);
                }
              }}
              onClick={() => choose(position)}
              className={cx(
                "flex items-center justify-between gap-4 rounded-control px-3 py-2.5",
                active === position && "bg-accent-tint",
              )}
            >
              <div className="min-w-0">
                <div className="text-control font-[600] text-ink">
                  {item.name}
                </div>
                <div className="mt-0.5 text-annot text-ink-2 [overflow-wrap:anywhere]">
                  {item.host}
                </div>
              </div>
              {position === selected && <Icon.check className="text-accent" />}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Navigation({ app }: { app?: AppState }) {
  const nav = useRef<HTMLElement>(null);
  const [line, setLine] = useState<{ left: number; width: number } | null>(null);
  const tab = app?.tab;

  useLayoutEffect(() => {
    const container = nav.current;
    const current = container?.querySelector<HTMLElement>('[aria-current="page"]');
    if (!container || !current) return;

    function measure() {
      if (!container || !current) return;

      const left = current.offsetLeft;
      const width = current.offsetWidth;
      setLine((previous) =>
        previous?.left === left && previous.width === width
          ? previous
          : { left, width },
      );

      if (left < container.scrollLeft) {
        container.scrollLeft = left;
      } else if (left + width > container.scrollLeft + container.clientWidth) {
        container.scrollLeft = left + width - container.clientWidth;
      }
    }

    measure();

    const observer = new ResizeObserver(measure);
    observer.observe(container);
    container.querySelectorAll("a").forEach((link) => observer.observe(link));
    return () => observer.disconnect();
  }, [tab]);

  const itemClass =
    "inline-flex h-full shrink-0 items-center whitespace-nowrap text-control font-[600]";

  return (
    <nav
      ref={nav}
      aria-label="Store report"
      className={cx(
        "nav-scroll relative col-span-full row-start-2 flex h-full min-w-0",
        "items-center gap-5 overflow-x-auto overscroll-x-contain",
        "lg:col-span-1 lg:col-start-3 lg:row-start-1 lg:gap-6 xl:gap-8",
      )}
    >
      {TABS.map(({ id, label }) =>
        app ? (
          <a
            key={id}
            href={`#/${app.slug}/${id}`}
            aria-current={app.tab === id ? "page" : undefined}
            onClick={(event) => {
              if (
                event.button !== 0 ||
                event.metaKey ||
                event.ctrlKey ||
                event.shiftKey ||
                event.altKey
              ) return;
              event.preventDefault();
              app.go(id);
            }}
            className={cx(
              itemClass,
              "transition-colors duration-120 focus-visible:outline-offset-[-3px]",
              app.tab === id ? "text-accent" : "text-ink-2 hover:text-ink",
            )}
          >
            {label}
          </a>
        ) : (
          <span key={id} aria-disabled="true" className={cx(itemClass, "text-ink-3")}>
            {label}
          </span>
        ),
      )}
      {app && line && (
        <span
          aria-hidden="true"
          className={cx(
            "pointer-events-none absolute bottom-0 left-0 h-[3px] rounded-t-full",
            "bg-accent transition-[transform,width] duration-160 ease-snap",
          )}
          style={{ width: line.width, transform: `translateX(${line.left}px)` }}
        />
      )}
    </nav>
  );
}

function ThemeToggle({ app }: { app?: AppState }) {
  const [initialDark, setInitialDark] = useState(() =>
    document.documentElement.classList.contains("dark"),
  );
  const dark = app ? app.theme === "dark" : initialDark;
  const label = dark ? "Switch to light theme" : "Switch to dark theme";

  function toggle() {
    if (app) {
      app.toggleTheme();
      return;
    }

    // The index may still be loading, before AppProvider can mount.
    const next = !initialDark;
    document.documentElement.classList.toggle("dark", next);
    setInitialDark(next);
    try {
      localStorage.setItem("legible-theme", next ? "dark" : "light");
    } catch {
      // Theme switching remains available when storage is unavailable.
    }
  }

  return (
    <button
      type="button"
      onClick={toggle}
      aria-label={label}
      title={label}
      className={cx(
        "col-start-3 row-start-1 grid size-9 place-items-center rounded-control",
        "text-ink-2 transition-colors duration-120 hover:bg-hover hover:text-ink",
        "lg:col-start-4 lg:size-10",
      )}
    >
      {dark ? <Icon.sun className="size-5" /> : <Icon.moon className="size-5" />}
    </button>
  );
}

function Frame({ app, children }: { app?: AppState; children: ReactNode }) {
  return (
    <div className="flex min-h-dvh flex-col">
      <button
        type="button"
        onClick={() => document.getElementById("main-content")?.focus()}
        className="sr-only focus:fixed focus:top-3 focus:left-6 focus:z-[60] focus:not-sr-only focus:rounded-control focus:bg-accent focus:px-4 focus:py-2 focus:text-on-accent"
      >
        Skip to content
      </button>

      <header className="sticky top-0 z-40 h-[72px] bg-canvas shadow-[inset_0_-1px_0_var(--line)]">
        <div className="shell relative grid h-full grid-cols-[auto_minmax(0,1fr)_auto] grid-rows-[40px_32px] items-center gap-x-2 lg:grid-cols-[auto_minmax(0,1fr)_auto_auto] lg:grid-rows-[72px] lg:gap-x-5 xl:gap-x-8">
          <div className="flex shrink-0 items-center gap-2 border-r border-line pr-3 lg:pr-6">
            <LegibleMark size={30} className="size-6 shrink-0 lg:size-[30px]" />
            <span className="text-pane font-[700] tracking-[-0.6px] text-ink lg:text-section">
              Legible
            </span>
          </div>
          {app ? <StoreSwitcher /> : <Skeleton className="h-5 w-36 max-w-full" />}
          <Navigation app={app} />
          <ThemeToggle app={app} />
        </div>
      </header>

      <main id="main-content" tabIndex={-1} className="min-w-0 flex-1 py-8 outline-none">
        <div className="shell">{children}</div>
      </main>

      <footer className="shell">
        <div className="flex flex-col gap-3 border-t border-line py-5 text-annot font-[450] text-ink-2 lg:flex-row lg:items-start lg:justify-between lg:gap-8">
          <p className="max-w-[94ch]">
            Legible predicts how an average viewer sees a page and measures what
            AI shoppers do in benchmark runs. Predictions are not measurements of
            your visitors.
          </p>
          <p className="shrink-0 whitespace-nowrap text-ink-3">
            Built for EEG/HACK 2026
          </p>
        </div>
      </footer>
    </div>
  );
}

function Loading({ message }: { message: string }) {
  return (
    <div role="status" aria-live="polite">
      <p className="text-annot font-[500] text-ink-2">{message}</p>
      <div aria-hidden="true" className="mt-4 space-y-3">
        <Skeleton className="h-9 w-[min(28rem,80%)]" />
        <Skeleton className="h-5 w-[min(40rem,95%)]" />
        <div className="mt-8 grid gap-4 lg:grid-cols-12 xl:gap-6">
          <div className="rounded-surface bg-surface p-6 lg:col-span-8">
            <div className="grid grid-cols-2 gap-6 divide-x divide-line">
              {[false, true].map((right) => (
                <div key={String(right)} className={right ? "pl-6" : "pr-6"}>
                  <Skeleton className="h-6 w-2/3" />
                  <Skeleton className="mt-5 h-52 w-full" />
                  <Skeleton className="mt-5 h-4 w-3/4" />
                </div>
              ))}
            </div>
          </div>
          <div className="space-y-5 rounded-surface bg-surface p-6 lg:col-span-4">
            <Skeleton className="h-6 w-1/2" />
            <Skeleton className="h-7 w-3/4" />
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-4/5" />
          </div>
        </div>
      </div>
    </div>
  );
}

function LoadError({ message }: { message: string }) {
  return (
    <div role="alert">
      <Empty
        title={message}
        action={
          <button
            type="button"
            onClick={() => window.location.reload()}
            className="min-h-10 rounded-control bg-accent px-4 py-2 text-control font-[600] text-on-accent hover:opacity-90"
          >
            Try again
          </button>
        }
      />
    </div>
  );
}

function Workspace() {
  const app = useApp();
  const { slug, report, reportError, tab, setFixId, setFocus, setRunIds } = app;
  const previousSlug = useRef(slug);
  const Screen = SCREENS[tab];

  useLayoutEffect(() => {
    if (previousSlug.current === slug) return;
    previousSlug.current = slug;

    // Hash navigation can change stores without going through setSlug().
    setFixId(null);
    setFocus(null);
    setRunIds(null);
    window.scrollTo({ top: 0 });
  }, [slug, setFixId, setFocus, setRunIds]);

  return (
    <Frame app={app}>
      {reportError !== null ? (
        <LoadError message="We couldn’t load this store’s report." />
      ) : report?.store.slug !== slug ? (
        <Loading message="Loading this store’s report…" />
      ) : (
        <Screen key={slug} />
      )}
    </Frame>
  );
}

function IndexedApp({ index }: { index: Index }) {
  const [slug, setSlugRaw] = useState(() => initialSlug(index));
  const { data, error } = useReport(slug);
  const [requestedSlug, setRequestedSlug] = useState(slug);

  // useReport resets in an effect. Suppress the preceding request's error
  // during the render between changing the slug and starting that effect.
  useEffect(() => setRequestedSlug(slug), [slug]);

  const report = data?.store.slug === slug ? data : null;
  const reportError = requestedSlug === slug ? error : null;

  return (
    <AppProvider
      index={index}
      report={report}
      reportError={reportError}
      slug={slug}
      setSlugRaw={setSlugRaw}
    >
      <Workspace />
    </AppProvider>
  );
}

export default function App() {
  const { data: index, error } = useIndex();

  if (error !== null) {
    return (
      <Frame>
        <LoadError message="We couldn’t load the store list." />
      </Frame>
    );
  }

  if (!index) {
    return (
      <Frame>
        <Loading message="Loading stores…" />
      </Frame>
    );
  }

  if (index.stores.length === 0) {
    return (
      <Frame>
        <Empty title="No store reports are available." />
      </Frame>
    );
  }

  return <IndexedApp index={index} />;
}
