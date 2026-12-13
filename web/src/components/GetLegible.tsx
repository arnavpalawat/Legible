import { useEffect, useState } from "react";
import { useApp } from "../state";
import type { Affects, Report } from "../types";
import { download, fetchFixPack, useWhopAccount, type FixPack } from "../whop";
import CheckoutModal from "./CheckoutModal";
import { LEGIBLE_STORE } from "../pay";
import { AffectsChip, ExternalLink, Icon } from "./ui";

const primary =
  "inline-flex h-12 items-center justify-center gap-2 rounded-full bg-fg px-7 text-ui font-[600] text-bg transition-opacity hover:opacity-85 focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-fg";
const quiet = "font-mono text-mono text-fg-3 no-underline hover:text-fg";

/**
 * Legible itself: Sign in with Whop → embedded Whop checkout → Legible Pro unlocked. Used on Overview and Agent-ready.
 * Who has Legible Pro is decided on the server (Whop's payment.succeeded webhook, or a live membership check);
 * this component only asks /api/whop/session. Without that API (a static deploy) it is the plain checkout.
 */
export default function GetLegible({ report }: { report: Report }) {
  const { theme } = useApp();
  const [open, setOpen] = useState(false);
  const whop = useWhopAccount();
  const { legible } = report;
  const short = legible.price.trim().replace(/\s*\/\s*(?:month|mo)$/i, "/mo");
  const [amount, per] = legible.price.split("/").map((x) => x.trim());
  const planId = whop.config?.plan_id ?? legible.plan_id;
  const fallbackUrl = whop.config?.checkout_url ?? legible.checkout;

  const user = whop.session?.signed_in ? whop.session.user : undefined;
  const unlocked = Boolean(whop.session?.pro?.unlocked);
  const canSignIn = whop.available && whop.config?.sign_in;
  const who = user ? (user.username ? `@${user.username}` : user.name ?? "your Whop account") : "";

  const openCheckout = (e: React.MouseEvent<HTMLButtonElement>) => {
    e.currentTarget.focus({ preventScroll: true });
    setOpen(true);
  };

  return (
    <section aria-labelledby="get-legible" className="shell mt-32">
      <div className="grid gap-10 rounded-[14px] bg-raise p-8 ring-1 ring-line md:p-12 lg:grid-cols-12">
        <div className="lg:col-span-7">
          <h2 id="get-legible" className="text-[clamp(36px,4.4vw,56px)] leading-[1] font-[600] tracking-[-0.05em] text-fg">
            {unlocked ? "Legible Pro is on." : "Get Legible for your store."}
          </h2>
          <p className="mt-5 max-w-[46ch] text-body text-fg-2">
            {unlocked
              ? `Your ranked fix pack for ${report.store.name} is below, ready to download and ship.`
              : "Scans of your store for people and AI shoppers, one ranked list of fixes, and your store’s MCP. Legible Pro adds the downloadable fix pack."}
          </p>
          {user && (
            <p className="mt-5 flex flex-wrap items-center gap-x-3 gap-y-1 text-ui text-fg-3">
              <span>Signed in with Whop as <span className="text-fg">{who}</span></span>
              <button type="button" onClick={() => void whop.signOut()} className="cursor-pointer underline-offset-4 hover:text-fg hover:underline">
                Sign out
              </button>
            </p>
          )}
          {whop.signinFailed && !user && (
            <p role="alert" className="mt-5 text-ui text-fg">Sign in with Whop didn’t finish. Try again.</p>
          )}
        </div>

        <div className="flex flex-col justify-end lg:col-span-5 lg:items-end">
          {unlocked ? (
            <ProBadge source={whop.session?.pro} />
          ) : (
            <p className="flex items-baseline gap-2">
              <span className="tnum text-[64px] leading-none font-[600] tracking-[-0.05em] text-fg">{amount}</span>
              {per && <span className="text-ui text-fg-3">/ {per}</span>}
            </p>
          )}

          <div aria-live="polite" className="contents">
            {whop.waiting && (
              <p role="status" className="mt-6 max-w-[34ch] text-ui text-fg lg:text-right">
                Payment done. Waiting for Whop to confirm it to our server…
              </p>
            )}
            {whop.timedOut && !unlocked && (
              <p role="status" className="mt-6 max-w-[34ch] text-ui text-fg lg:text-right">
                Whop hasn’t confirmed the payment yet.{" "}
                <button type="button" onClick={whop.waitForUnlock} className="cursor-pointer underline underline-offset-4">Check again</button>
              </p>
            )}
          </div>

          {!unlocked && !whop.waiting && (
            canSignIn && !user ? (
              <>
                <a href={whop.signInHref()} className={`${primary} mt-6`}>
                  <WhopMark /> Sign in with Whop
                </a>
                <p className="mt-3 max-w-[34ch] text-cap text-fg-3 lg:text-right">Sign in first so Legible Pro unlocks on your Whop account.</p>
              </>
            ) : (
              <button type="button" aria-haspopup="dialog" onClick={openCheckout} className={`${primary} mt-6`}>
                Get Legible, {short}
              </button>
            )
          )}
          {!unlocked && (
            <ExternalLink href={fallbackUrl} className={`mt-3 ${quiet}`}>
              or open the checkout on Whop
            </ExternalLink>
          )}
        </div>
      </div>

      {unlocked && <FixPackPanel slug={report.store.slug} />}

      <CheckoutModal
        open={open}
        onClose={() => setOpen(false)}
        planId={planId}
        fallbackUrl={fallbackUrl}
        price={legible.price}
        theme={theme}
        environment={whop.config?.environment}
        metadata={user ? { legible_store: report.store.slug } : undefined}
        bilt={whop.available ? { store: LEGIBLE_STORE } : undefined}
        onComplete={() => {
          if (!whop.available) return;
          setOpen(false);
          whop.waitForUnlock();
        }}
      />
    </section>
  );
}

function ProBadge({ source }: { source: { unlocked: boolean; source?: string } | undefined }) {
  const via = source && "source" in source && source.source === "webhook" ? "unlocked by Whop’s payment webhook" : "active Whop membership";
  return (
    <p className="inline-flex items-center gap-2 rounded-full bg-hover px-4 py-2 text-ui font-[600] text-fg">
      <Icon.check className="size-4" /> Legible Pro · {via}
    </p>
  );
}

function WhopMark() {
  return (
    <svg aria-hidden="true" viewBox="0 0 16 16" className="size-4" fill="currentColor">
      <circle cx="4" cy="8" r="2.4" /><circle cx="8" cy="8" r="2.4" /><circle cx="12" cy="8" r="2.4" />
    </svg>
  );
}

/** The paid feature: the store's fix pack, fetched from the server (which refuses it without Legible Pro). */
function FixPackPanel({ slug }: { slug: string }) {
  const [state, setState] = useState<{ pack: FixPack; raw: string } | { error: number } | null>(null);
  useEffect(() => {
    let live = true;
    void fetchFixPack(slug).then((r) => live && setState(r));
    return () => { live = false; };
  }, [slug]);

  if (!state) return <p className="mt-6 text-ui text-fg-3" role="status">Loading your fix pack…</p>;
  if ("error" in state) {
    return <p className="mt-6 text-ui text-fg" role="alert">Couldn’t load the fix pack ({state.error || "network"}). Reload to try again.</p>;
  }
  const { pack, raw } = state;
  return (
    <div className="mt-6 rounded-[14px] bg-raise p-8 ring-1 ring-line md:p-12">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h3 className="text-h3 font-[650] text-fg">Fix pack: {pack.store.name}</h3>
          <p className="mt-2 text-ui text-fg-3">{pack.fixes.length} fixes, most important first. Each is a small visible text change.</p>
        </div>
        <button type="button" onClick={() => download(`legible-fixpack-${slug}.json`, raw)} className={primary}>
          Download fix pack (.json)
        </button>
      </div>
      {pack.proven && (
        <p className="mt-6 text-body text-fg-2">
          Proven fix: “{pack.proven.fix_text}” took wrong picks from {pack.proven.ab.wrong_before}/{pack.proven.ab.runs} to{" "}
          {pack.proven.ab.wrong_after}/{pack.proven.ab.runs} in an A/B with AI shoppers.
        </p>
      )}
      <ol className="mt-6 divide-y divide-line">
        {pack.fixes.map((f) => (
          <li key={f.id} className="grid gap-2 py-4 sm:grid-cols-[3rem_1fr_auto] sm:items-start">
            <span className="tnum text-ui font-[600] text-fg-3">{f.rank}</span>
            <div>
              <p className="text-ui font-[600] text-fg">{f.fix}</p>
              {f.where && <p className="mt-1 text-cap text-fg-3">{f.where}</p>}
            </div>
            <AffectsChip affects={f.affects as Affects} />
          </li>
        ))}
      </ol>
    </div>
  );
}
