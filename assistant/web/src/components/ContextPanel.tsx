import type { ReactNode } from "react";
import type { MemberContext } from "../types";

const usd = (cents: number) => `$${(cents / 100).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

function Section({ title, source, children }: { title: string; source?: string; children: ReactNode }) {
  return (
    <section className="border-t border-line py-4 first:border-t-0 first:pt-0">
      <div className="mb-2 flex items-baseline justify-between gap-2">
        <h3 className="text-[11px] font-semibold uppercase tracking-[0.12em] text-muted">{title}</h3>
        {source && <span className="truncate font-mono text-[10px] text-faint" title={`From the Bilt Member MCP tool ${source}`}>{source}</span>}
      </div>
      {children}
    </section>
  );
}

const Skeleton = ({ w = "w-24" }: { w?: string }) => <div className={`h-4 ${w} animate-pulse rounded bg-line/70`} />;

export function ContextPanel({ member, mode }: { member: MemberContext; mode: "live" | "replay" }) {
  const { home, points, tier, biltCash, cards } = member;
  const progress = tier?.tierPoints != null && tier?.nextThreshold ? Math.min(1, tier.tierPoints / tier.nextThreshold) : undefined;
  const activeCards = cards?.items.filter((c) => c.status === "ACTIVE") ?? [];
  const products = [...new Set(activeCards.map((c) => c.product))];

  return (
    <div className="flex h-full flex-col">
      <div className="mb-4">
        <h2 className="font-display text-xl text-ink">Member context</h2>
        <p className="mt-0.5 text-xs text-muted">
          {mode === "live" ? "Live from the Bilt Member MCP" : "Replayed from recorded Bilt Member MCP reads"}
        </p>
      </div>

      <Section title="Home" source={home?.source}>
        {home ? (
          <div>
            <p className="text-[15px] font-medium text-ink">{home.city}{home.state && `, ${home.state}`}</p>
            <p className="mt-0.5 text-xs text-muted">{home.kind}</p>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {member.leases && <Tag>{member.leases.count ? `${member.leases.count} lease${member.leases.count > 1 ? "s" : ""}` : "No lease on file"}</Tag>}
              <Tag>{home.autopay ? "Autopay on" : "No autopay"}</Tag>
            </div>
          </div>
        ) : <Skeleton w="w-32" />}
      </Section>

      <Section title="Points" source={points?.source}>
        {points ? (
          <div>
            <p className="font-display text-3xl leading-none text-ink">{points.available.toLocaleString()}<span className="ml-1 font-sans text-sm text-muted">pts</span></p>
            {tier && (
              <div className="mt-3">
                <div className="flex justify-between text-xs text-muted"><span>{tier.name}</span>{tier.next && <span>{tier.next}</span>}</div>
                {progress !== undefined && (
                  <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-line" role="progressbar" aria-valuenow={Math.round(progress * 100)} aria-label="Progress to next tier">
                    <div className="h-full rounded-full bg-accent" style={{ width: `${Math.max(2, progress * 100)}%` }} />
                  </div>
                )}
                {tier.tierPoints != null && tier.nextThreshold != null && (
                  <p className="mt-1 text-[11px] text-faint">{tier.tierPoints.toLocaleString()} of {tier.nextThreshold.toLocaleString()} tier points</p>
                )}
              </div>
            )}
          </div>
        ) : <Skeleton />}
      </Section>

      <Section title="Bilt Cash" source={biltCash?.source}>
        {biltCash ? (
          <div>
            <p className="font-display text-3xl leading-none text-ink">{usd(biltCash.balanceCents)}</p>
            {biltCash.expiring.length > 0 && (
              <div className="mt-3">
                <p className="mb-1.5 text-xs text-muted">Expires soonest</p>
                <ul className="space-y-1">
                  {biltCash.expiring.slice(0, 4).map((r, i) => (
                    <li key={i} className={`flex justify-between rounded-md px-2 py-1 text-xs ${i === 0 ? "bg-amber-soft text-amber" : "text-muted"}`}>
                      <span>{r.expires}</span><span className="font-medium tabular-nums">{r.amount}</span>
                    </li>
                  ))}
                </ul>
                {biltCash.expiring.length > 4 && <p className="mt-1 px-2 text-[11px] text-faint">+{biltCash.expiring.length - 4} later</p>}
              </div>
            )}
          </div>
        ) : <Skeleton />}
      </Section>

      <Section title="Cards" source={cards?.source}>
        {cards ? (
          <p className="text-sm text-ink">
            {activeCards.length ? `${activeCards.length} active · ${products.join(", ")}` : "No active Bilt card"}
          </p>
        ) : <Skeleton w="w-28" />}
      </Section>

      {(member.reservations || member.fitnessCredits) && (
        <Section title="Bookings">
          <div className="flex flex-wrap gap-1.5">
            {member.reservations && <Tag>{member.reservations.count ? `${member.reservations.count} upcoming reservation${member.reservations.count > 1 ? "s" : ""}` : "No upcoming reservations"}</Tag>}
            {member.fitnessCredits && <Tag>{member.fitnessCredits.total} fitness credits</Tag>}
          </div>
        </Section>
      )}
    </div>
  );
}

export const Tag = ({ children, tone = "plain" }: { children: ReactNode; tone?: "plain" | "accent" | "amber" | "live" }) => {
  const tones = { plain: "border-line bg-card text-muted", accent: "border-accent/20 bg-accent-soft text-accent", amber: "border-amber/20 bg-amber-soft text-amber", live: "border-live/20 bg-live-soft text-live" };
  return <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${tones[tone]}`}>{children}</span>;
};
