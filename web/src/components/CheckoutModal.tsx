import {
  Component,
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { loadWhop } from "@whop/elements";
import {
  Checkout,
  CheckoutElement,
  WhopElements,
} from "@whop/elements-react";
import { ExternalLink, Icon, Skeleton, cx } from "./ui";

type Theme = "dark" | "light";

type CheckoutStatus = "loading" | "slow" | "ready" | "error";

type WhopLoad = ReturnType<typeof loadWhop>;

const FALLBACK_DELAY_MS = 15_000;

// Cache the initialization, not the checkout session. Each opening mounts
// a fresh checkout tree with the same lazily initialized Whop instance.
let whopInitialization: Promise<{ elements: WhopLoad }> | undefined;

async function initializeWhop(): Promise<{ elements: WhopLoad }> {
  const elements = loadWhop();

  // Catch SDK initialization failures before mounting the provider, while
  // preserving the original loadWhop() return value expected by WhopElements.
  await elements;

  return { elements };
}

function getWhop() {
  whopInitialization ??= initializeWhop();
  return whopInitialization;
}

class WhopErrorBoundary extends Component<
  {
    children: ReactNode;
    onError: () => void;
  },
  { failed: boolean }
> {
  override state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  override componentDidCatch() {
    this.props.onError();
  }

  override render() {
    return this.state.failed ? null : this.props.children;
  }
}

function CheckoutLoading({
  slow,
  fallbackUrl,
}: {
  slow: boolean;
  fallbackUrl: string;
}) {
  return (
    <div className="space-y-5">
      <div
        role="status"
        aria-live="polite"
        aria-atomic="true"
        className="space-y-2"
      >
        <p className="text-body text-ink-2">
          Loading Whop checkout…
        </p>

        {slow && (
          <ExternalLink
            href={fallbackUrl}
            className="inline-flex min-h-10 items-center gap-1.5 rounded-control text-control font-[600] text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          >
            Open it on Whop instead.
          </ExternalLink>
        )}
      </div>

      <div aria-hidden="true" className="space-y-5">
        <div className="space-y-2">
          <Skeleton className="h-4 w-1/3 rounded-badge" />
          <Skeleton className="h-11 w-full rounded-control" />
        </div>

        <div className="space-y-2">
          <Skeleton className="h-4 w-1/4 rounded-badge" />
          <Skeleton className="h-11 w-full rounded-control" />

          <div className="grid grid-cols-2 gap-3">
            <Skeleton className="h-11 rounded-control" />
            <Skeleton className="h-11 rounded-control" />
          </div>
        </div>

        <Skeleton className="h-11 w-full rounded-control" />
      </div>
    </div>
  );
}

function CheckoutError({ fallbackUrl }: { fallbackUrl: string }) {
  return (
    <div className="flex flex-col items-start gap-5 py-4">
      <p role="alert" className="max-w-[42ch] text-body text-ink">
        Checkout couldn't be loaded here. Open it on Whop instead.
      </p>

      <ExternalLink
        href={fallbackUrl}
        className="inline-flex min-h-11 items-center justify-center gap-2 rounded-control bg-accent px-4 py-3 text-control font-[600] text-on-accent! transition-colors duration-150 hover:bg-accent/90 focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-accent motion-reduce:transition-none"
      >
        Open checkout on Whop
      </ExternalLink>
    </div>
  );
}

function CheckoutBody({
  planId,
  fallbackUrl,
  theme,
}: {
  planId: string;
  fallbackUrl: string;
  theme: Theme;
}) {
  const [status, setStatus] = useState<CheckoutStatus>("loading");
  const [load, setLoad] = useState<WhopLoad | null>(null);

  const appearance = useMemo(
    () => ({ theme: { appearance: theme, accentColor: "iris" as const, grayColor: "slate" as const } }),
    [theme],
  );

  const handleReady = useCallback(() => {
    setStatus((current) => (current === "error" ? current : "ready"));
  }, []);

  const handleError = useCallback(() => {
    setStatus("error");
  }, []);

  useEffect(() => {
    let live = true;

    getWhop().then(
      ({ elements }) => {
        if (live) setLoad(() => elements);
      },
      () => {
        if (live) handleError();
      },
    );

    return () => {
      live = false;
    };
  }, [handleError]);

  useEffect(() => {
    if (status !== "loading") return;

    const timer = window.setTimeout(() => {
      setStatus((current) => (current === "loading" ? "slow" : current));
    }, FALLBACK_DELAY_MS);

    return () => window.clearTimeout(timer);
  }, [status]);

  if (status === "error") {
    return <CheckoutError fallbackUrl={fallbackUrl} />;
  }

  const pending = status === "loading" || status === "slow";

  return (
    <div className={cx("relative min-w-0", pending && "overflow-hidden")}>
      {pending && (
        <CheckoutLoading
          slow={status === "slow"}
          fallbackUrl={fallbackUrl}
        />
      )}

      {load !== null && (
        <div
          aria-hidden={pending ? true : undefined}
          className={cx(
            "min-w-0",
            // Keep the real checkout mounted and at its available width while
            // it initializes. A slow response must not restart the session.
            pending && "invisible absolute inset-x-0 top-0",
          )}
        >
          <WhopErrorBoundary onError={handleError}>
            <WhopElements elements={load} appearance={appearance}>
              <Checkout plan={planId}>
                <CheckoutElement
                  onReady={handleReady}
                  onError={handleError}
                />
              </Checkout>
            </WhopElements>
          </WhopErrorBoundary>
        </div>
      )}
    </div>
  );
}

export default function CheckoutModal(props: {
  open: boolean;
  onClose: () => void;
  planId: string;
  fallbackUrl: string;
  price: string;
  theme: "dark" | "light";
}) {
  const { open, onClose, planId, fallbackUrl, price, theme } = props;

  const dialogRef = useRef<HTMLDialogElement>(null);
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const footerRef = useRef<HTMLElement>(null);
  const backdropPress = useRef(false);

  const titleId = useId();
  const priceId = useId();

  useLayoutEffect(() => {
    if (!open) return;

    const dialog = dialogRef.current;
    if (!dialog) return;

    const opener =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;

    const root = document.documentElement;
    const previousOverflow = root.style.overflow;
    const previousPadding = root.style.paddingRight;
    const scrollbarWidth = window.innerWidth - root.clientWidth;

    // Avoid moving the underlying workspace when its scrollbar disappears.
    if (scrollbarWidth > 0) {
      const currentPadding = Number.parseFloat(
        window.getComputedStyle(root).paddingRight,
      );

      root.style.paddingRight = `${currentPadding + scrollbarWidth}px`;
    }

    root.style.overflow = "hidden";

    // showModal places the dialog in the browser's top layer and makes the
    // rest of the document inert, including content outside the React root.
    if (!dialog.open) dialog.showModal();

    closeButtonRef.current?.focus({ preventScroll: true });

    return () => {
      if (dialog.open) dialog.close();

      root.style.overflow = previousOverflow;
      root.style.paddingRight = previousPadding;
      backdropPress.current = false;

      if (opener?.isConnected) {
        opener.focus({ preventScroll: true });
      }
    };
  }, [open]);

  function handleKeyDown(event: KeyboardEvent<HTMLDialogElement>) {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      onClose();
      return;
    }

    if (event.key !== "Tab") return;

    // The header close button and persistent footer link are the stable
    // boundaries, even while Whop changes its own focusable iframe contents.
    const first = closeButtonRef.current;
    const last = footerRef.current?.querySelector<HTMLAnchorElement>("a[href]");

    if (!first || !last) return;

    const active = document.activeElement;

    if (event.shiftKey && (active === first || active === dialogRef.current)) {
      event.preventDefault();
      last.focus({ preventScroll: true });
    } else if (!event.shiftKey && active === last) {
      event.preventDefault();
      first.focus({ preventScroll: true });
    } else if (!event.shiftKey && active === dialogRef.current) {
      event.preventDefault();
      first.focus({ preventScroll: true });
    }
  }

  if (!open) return null;

  return createPortal(
    <dialog
      ref={dialogRef}
      role="dialog"
      aria-modal="true"
      aria-labelledby={titleId}
      aria-describedby={priceId}
      onKeyDown={handleKeyDown}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onPointerDown={(event) => {
        backdropPress.current = event.target === event.currentTarget;
      }}
      onPointerCancel={() => {
        backdropPress.current = false;
      }}
      onClick={(event) => {
        // Requiring both ends of the press to be outside prevents a drag
        // that starts inside the checkout from dismissing it accidentally.
        const dismiss =
          backdropPress.current && event.target === event.currentTarget;

        backdropPress.current = false;

        if (dismiss) onClose();
      }}
      className="fixed inset-0 m-auto max-h-[90vh] w-[560px] max-w-[calc(100%_-_2rem)] overflow-hidden rounded-surface border-0 bg-surface p-0 text-ink shadow-2xl outline-none backdrop:bg-black/50 motion-safe:transition-transform motion-safe:duration-[160ms] motion-safe:ease-snap motion-safe:starting:scale-[0.98] motion-safe:backdrop:transition-colors motion-safe:backdrop:duration-[160ms] motion-safe:backdrop:ease-snap motion-safe:starting:backdrop:bg-black/0"
    >
      <div className="flex max-h-[90vh] min-w-0 flex-col rounded-surface border border-line bg-surface supports-[height:100dvh]:max-h-[90dvh]">
        <header className="flex shrink-0 items-start justify-between gap-4 border-b border-line px-5 py-4 sm:px-6 sm:py-5">
          <div className="min-w-0">
            <h2
              id={titleId}
              className="text-section font-[650] text-ink"
            >
              Get Legible
            </h2>

            <p
              id={priceId}
              className="mt-1 text-lead font-[500] text-ink-2 tabular-nums"
            >
              {price}
            </p>
          </div>

          <button
            ref={closeButtonRef}
            type="button"
            aria-label="Close checkout"
            onClick={onClose}
            className="-mr-2 inline-flex size-10 shrink-0 cursor-pointer items-center justify-center rounded-control text-ink-2 transition-colors duration-150 hover:bg-hover hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent motion-reduce:transition-none"
          >
            <Icon.close className="size-5" />
          </button>
        </header>

        <div className="min-h-0 min-w-0 flex-1 overflow-x-hidden overflow-y-auto overscroll-contain p-5 sm:p-6">
          <CheckoutBody
            key={planId}
            planId={planId}
            fallbackUrl={fallbackUrl}
            theme={theme}
          />
        </div>

        <footer
          ref={footerRef}
          className="flex shrink-0 items-center justify-center border-t border-line px-5 py-3 sm:px-6"
        >
          <ExternalLink
            href={fallbackUrl}
            className="inline-flex min-h-10 items-center gap-1.5 rounded-control px-2 text-control font-[600] text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          >
            Open checkout on Whop
          </ExternalLink>
        </footer>
      </div>
    </dialog>,
    document.body,
  );
}
