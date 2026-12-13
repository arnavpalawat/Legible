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
import BiltPay from "./BiltPay";
import { payInfo, type PayInfo } from "../pay";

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
        <p className="text-body text-fg-2">
          Loading Whop checkout…
        </p>

        {slow && (
          <ExternalLink
            href={fallbackUrl}
            className="inline-flex min-h-10 items-center gap-1.5 rounded-full text-ui font-[600] text-fg hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg"
          >
            Open it on Whop instead.
          </ExternalLink>
        )}
      </div>

      <div aria-hidden="true" className="space-y-5">
        <div className="space-y-2">
          <Skeleton className="h-4 w-1/3 rounded" />
          <Skeleton className="h-11 w-full rounded-full" />
        </div>

        <div className="space-y-2">
          <Skeleton className="h-4 w-1/4 rounded" />
          <Skeleton className="h-11 w-full rounded-full" />

          <div className="grid grid-cols-2 gap-3">
            <Skeleton className="h-11 rounded-full" />
            <Skeleton className="h-11 rounded-full" />
          </div>
        </div>

        <Skeleton className="h-11 w-full rounded-full" />
      </div>
    </div>
  );
}

function CheckoutError({ fallbackUrl }: { fallbackUrl: string }) {
  return (
    <div className="flex flex-col items-start gap-5 py-4">
      <p role="alert" className="max-w-[42ch] text-body text-fg">
        Checkout couldn't be loaded here. Open it on Whop instead.
      </p>

      <ExternalLink
        href={fallbackUrl}
        className="inline-flex min-h-11 items-center justify-center gap-2 rounded-full bg-fg px-4 py-3 text-ui font-[600] text-bg! transition-colors duration-150 hover:bg-fg/85 focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-fg motion-reduce:transition-none"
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
  environment,
  metadata,
  onComplete,
}: {
  planId: string;
  fallbackUrl: string;
  theme: Theme;
  environment?: "production" | "sandbox";
  metadata?: Record<string, string>;
  onComplete?: () => void;
}) {
  const [status, setStatus] = useState<CheckoutStatus>("loading");
  const [load, setLoad] = useState<WhopLoad | null>(null);

  const appearance = useMemo(
    () => ({ theme: { appearance: theme, accentColor: "gray" as const, grayColor: "gray" as const } }),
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
            <WhopElements elements={load} appearance={appearance} environment={environment}>
              <Checkout
                plan={planId}
                metadata={metadata}
                // Display only: the unlock comes from Whop's payment.succeeded webhook on our server, and the
                // page polls the server for it (https://docs.whop.com/developer/guides/embed-checkout.md#1-3).
                onComplete={(completion) => {
                  if (completion.result === "payment") onComplete?.();
                }}
              >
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

function PayOption({ title, detail, onClick, disabled }: { title: string; detail: string; onClick: () => void; disabled?: boolean }) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className="flex min-h-24 cursor-pointer flex-col items-start gap-1 rounded-[12px] bg-raise p-4 text-left ring-1 ring-line transition-colors duration-150 hover:ring-fg focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg disabled:cursor-default disabled:opacity-50 disabled:hover:ring-line motion-reduce:transition-none"
    >
      <span className="text-ui font-[650] text-fg">{title}</span>
      <span className="text-cap text-fg-3">{detail}</span>
    </button>
  );
}

export default function CheckoutModal(props: {
  open: boolean;
  onClose: () => void;
  planId: string;
  fallbackUrl: string;
  price: string;
  theme: "dark" | "light";
  environment?: "production" | "sandbox";
  /** Copied by Whop onto the payment and its webhooks. Informational only: never used to decide who is unlocked. */
  metadata?: Record<string, string>;
  /** The buyer paid inside the element. Start waiting for the server-side unlock; don't unlock from this. */
  onComplete?: () => void;
  /**
   * Offer Pay with Bilt (staging) next to Whop: the dialog opens on "How do you want to pay?" with two equal options.
   * `store` is the store MCP name the plan is sold from (/pay/<store>/<plan_id>, mcp/src/pay-page.ts).
   */
  bilt?: { store: string };
}) {
  const { open, onClose, planId, fallbackUrl, price, theme, environment, metadata, onComplete, bilt } = props;
  const [method, setMethod] = useState<"choose" | "whop" | "bilt">(bilt ? "choose" : "whop");
  const [info, setInfo] = useState<PayInfo | "unavailable" | null>(null);

  // Every opening starts at the chooser (nobody is pushed into either option); Bilt's availability comes from the server.
  useEffect(() => {
    if (!open) return;
    setMethod(bilt ? "choose" : "whop");
    if (!bilt) return;
    let live = true;
    setInfo(null);
    void payInfo(bilt.store, planId).then((r) => {
      if (live) setInfo(r.ok && r.data.bilt ? r.data : "unavailable");
    });
    return () => { live = false; };
  }, [open, bilt?.store, planId]);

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
      className="fixed inset-0 m-auto max-h-[90vh] w-[560px] max-w-[calc(100%_-_2rem)] overflow-hidden rounded-[14px] border-0 bg-raise p-0 text-fg shadow-2xl outline-none backdrop:bg-black/50 motion-safe:transition-transform motion-safe:duration-[160ms] motion-safe:ease-out motion-safe:starting:scale-[0.98] motion-safe:backdrop:transition-colors motion-safe:backdrop:duration-[160ms] motion-safe:backdrop:ease-out motion-safe:starting:backdrop:bg-black/0"
    >
      <div className="flex max-h-[90vh] min-w-0 flex-col rounded-[14px] border border-line bg-raise supports-[height:100dvh]:max-h-[90dvh]">
        <header className="flex shrink-0 items-center justify-between gap-4 border-b border-line px-5 py-3 sm:px-6">
          <div className="min-w-0">
            <h2
              id={titleId}
              className="text-h3 font-[650] text-fg"
            >
              {method === "choose" ? "How do you want to pay?" : method === "bilt" ? "Pay with Bilt (staging)" : "Checkout"}
            </h2>

            <p
              id={priceId}
              className="sr-only"
            >
              {price}
            </p>
          </div>

          <button
            ref={closeButtonRef}
            type="button"
            aria-label="Close checkout"
            onClick={onClose}
            className="-mr-2 inline-flex size-10 shrink-0 cursor-pointer items-center justify-center rounded-full text-fg-2 transition-colors duration-150 hover:bg-hover hover:text-fg focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg motion-reduce:transition-none"
          >
            <Icon.close className="size-5" />
          </button>
        </header>

        <div className="min-h-0 min-w-0 flex-1 overflow-x-hidden overflow-y-auto overscroll-contain p-5 [scrollbar-gutter:stable] sm:p-6">
          {bilt && method !== "choose" && (
            <button
              type="button"
              onClick={() => setMethod("choose")}
              className="mb-4 -ml-2 inline-flex min-h-10 cursor-pointer items-center rounded-full px-2 text-ui text-fg-2 hover:text-fg hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg"
            >
              ← Choose another way to pay
            </button>
          )}

          {method === "choose" && (
            <div className="grid gap-3 sm:grid-cols-2">
              <PayOption title="Pay with Whop" detail="Card, Apple Pay and more, on Whop’s checkout" onClick={() => setMethod("whop")} />
              <PayOption
                title="Pay with Bilt (staging)"
                detail={info === "unavailable" ? "Not available right now" : "Bilt Checkout staging: test cards only, no real money"}
                disabled={info === "unavailable"}
                onClick={() => setMethod("bilt")}
              />
            </div>
          )}

          {method === "whop" && (
            <CheckoutBody
              key={planId}
              planId={planId}
              fallbackUrl={fallbackUrl}
              theme={theme}
              environment={environment}
              metadata={metadata}
              onComplete={onComplete}
            />
          )}

          {method === "bilt" && bilt && (
            info && info !== "unavailable"
              ? <BiltPay store={bilt.store} info={info} />
              : <p role="status" className="text-body text-fg-2">{info === "unavailable" ? "Pay with Bilt isn’t available right now." : "Loading…"}</p>
          )}
        </div>

        {/* Whop's own page as the fallback, only once Whop is chosen: the chooser stays even-handed. */}
        {method === "whop" && (
          <footer
            ref={footerRef}
            className="flex shrink-0 items-center justify-center border-t border-line px-5 py-3 sm:px-6"
          >
            <ExternalLink
              href={fallbackUrl}
              className="inline-flex min-h-10 items-center gap-1.5 rounded-full px-2 text-ui font-[600] text-fg hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg"
            >
              Open checkout on Whop
            </ExternalLink>
          </footer>
        )}
      </div>
    </dialog>,
    document.body,
  );
}
