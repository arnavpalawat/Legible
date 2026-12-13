import { useEffect, useId, useRef, useState } from "react";
import { biltStatus, openBiltCheckout, safeBiltLink, type BiltCheckout, type PayInfo } from "../pay";
import { ExternalLink, cx } from "./ui";

const POLL_MS = 10_000;
const POLLS = 30;

const button =
  "inline-flex min-h-11 items-center justify-center gap-2 rounded-full bg-fg px-5 py-3 text-ui font-[600] text-bg! transition-opacity hover:opacity-85 focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-fg disabled:opacity-50";
const quietButton =
  "inline-flex min-h-10 cursor-pointer items-center rounded-full px-3 text-ui font-[600] text-fg ring-1 ring-line hover:bg-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg";

/**
 * Pay with Bilt (staging): an optional demo-points field, then a Bilt Checkout STAGING link the person opens and
 * pays on Bilt's own page. Bilt's checkout sends X-Frame-Options: DENY, so it opens in a new tab rather than inline.
 * The server (mcp/src/pay-page.ts) opens the checkout and caps points; this never pays and never opens Bilt by itself.
 */
export default function BiltPay({ store, info }: { store: string; info: PayInfo }) {
  const [points, setPoints] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [checkout, setCheckout] = useState<(BiltCheckout & { link: string }) | null>(null);
  const [status, setStatus] = useState<{ text: string; paid: boolean }>({ text: "Not paid yet", paid: false });
  const timer = useRef<number | undefined>(undefined);
  const pointsId = useId();
  const helpId = useId();

  useEffect(() => () => window.clearInterval(timer.current), []);

  async function start() {
    const raw = points.trim();
    if (raw && !/^\d{1,6}$/.test(raw)) return setError("Points must be a whole number.");
    setBusy(true);
    setError(null);
    const r = await openBiltCheckout(store, info.plan_id, raw ? Number(raw) : 0);
    setBusy(false);
    if (!r.ok) return setError(r.error);
    const link = safeBiltLink(r.data.checkout_link);
    if (!link) return setError("No usable checkout link came back. Try again.");
    setCheckout({ ...r.data, link });
  }

  async function refresh(link: string) {
    const r = await biltStatus(store, info.plan_id, link);
    if (!r.ok) {
      window.clearInterval(timer.current);
      return setStatus({ text: "Unknown: couldn't read it from Bilt", paid: false });
    }
    if (r.data.paid) {
      window.clearInterval(timer.current);
      return setStatus({ text: "Paid (Bilt reports COMPLETED; a staging test payment)", paid: true });
    }
    setStatus({ text: `Not paid yet (${String(r.data.status).slice(0, 40)})`, paid: false });
  }

  function poll(link: string) {
    window.clearInterval(timer.current);
    let n = 0;
    timer.current = window.setInterval(() => {
      if (++n > POLLS) window.clearInterval(timer.current);
      else void refresh(link);
    }, POLL_MS);
  }

  return (
    <div className="space-y-5">
      <p className="inline-flex rounded-full px-3 py-1 text-cap font-[600] text-fg-2 ring-1 ring-line">
        {info.bilt_environment}
      </p>

      {!checkout && (
        <>
          {info.points && (
            <div className="space-y-2">
              <label htmlFor={pointsId} className="block text-ui font-[600] text-fg">Use Bilt points (optional)</label>
              <input
                id={pointsId}
                inputMode="numeric"
                maxLength={6}
                value={points}
                onChange={(e) => setPoints(e.target.value)}
                placeholder={`0 to ${info.max_points.toLocaleString("en-US")}`}
                aria-describedby={helpId}
                className="h-11 w-40 rounded-full bg-raise px-4 text-ui text-fg ring-1 ring-line focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg"
              />
              <p id={helpId} className="max-w-[46ch] text-cap text-fg-3">
                Demo points value ({info.cents_per_point}¢ per point); not checked against your Bilt balance, and no
                points are spent. Up to {info.max_points.toLocaleString("en-US")} points.
              </p>
            </div>
          )}
          <button type="button" onClick={() => void start()} disabled={busy} className={button}>
            {busy ? "Opening Bilt checkout…" : "Continue to Bilt"}
          </button>
        </>
      )}

      {error && <p role="alert" className="text-ui text-fg">{error}</p>}

      {checkout && (
        <div className="space-y-4">
          <dl className="divide-y divide-line text-ui">
            {checkout.first_payment && <Row label="First payment" value={checkout.first_payment} />}
            {checkout.coupon && (
              <Row
                label={checkout.coupon.kind === "points" && checkout.coupon.points ? `${checkout.coupon.points.toLocaleString("en-US")} Bilt points` : "Coupon"}
                value={`−${checkout.coupon.amount_off}${checkout.coupon.kind === "points" ? " (demo points value)" : ""}`}
              />
            )}
            <Row label="Amount due" value={checkout.amount} strong />
          </dl>
          <span onClickCapture={() => poll(checkout.link)}>
            <ExternalLink href={checkout.link} className={button}>Pay with Bilt (staging)</ExternalLink>
          </span>
          <p className="max-w-[46ch] text-cap text-fg-3">
            Opens Bilt’s own checkout page in a new tab. You pay there; nothing is paid until you do. Demo: the payee is
            Bilt’s test merchant, so this doesn’t unlock Legible Pro.
          </p>
          <p role="status" className="flex flex-wrap items-center gap-3 text-ui text-fg-2">
            <span>Status: <b className="font-[600] text-fg">{status.text}</b></span>
            {!status.paid && (
              <button type="button" onClick={() => void refresh(checkout.link)} className={quietButton}>Refresh</button>
            )}
          </p>
        </div>
      )}
    </div>
  );
}

function Row({ label, value, strong }: { label: string; value: string; strong?: boolean }) {
  return (
    <div className={cx("flex justify-between gap-4 py-2", strong && "font-[650] text-fg")}>
      <dt className={strong ? "" : "text-fg-2"}>{label}</dt>
      <dd className="tnum">{value}</dd>
    </div>
  );
}
