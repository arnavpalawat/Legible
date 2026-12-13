// DUMMY DATA. Bilt has no API that values or redeems points (docs/plans.md §2), so the points-to-dollars
// idea runs on a made-up rate. Every result built from this says so, in plain words, to the agent and the person.
export const DUMMY_CENTS_PER_POINT = 1.25;
export const DUMMY_LABEL =
  "DUMMY DATA: made-up rate of 1.25 cents per Bilt point for a demo. Not a Bilt valuation, and no points are spent.";

export const pointsToCents = (points: number) => Math.floor(points * DUMMY_CENTS_PER_POINT);
export const centsToPoints = (cents: number) => Math.ceil(cents / DUMMY_CENTS_PER_POINT);
export const usd = (cents: number) => `$${(cents / 100).toFixed(2)}`;

// Points applied on the Bilt side (checkout_with_bilt(points) and the pay page): the same caps everywhere.
export const MAX_POINTS_PER_CHECKOUT = 1000;  // $12.50 at the demo rate; points are unverified demo data, so keep it small
export const MIN_LEFT_CENTS = 100;            // points never cover the whole first payment: at least $1.00 is left for Bilt
/** The most points one checkout of a first payment of `firstCents` takes (0: points can't be used on it). */
export const pointsCapFor = (firstCents: number) =>
  Math.max(0, Math.min(MAX_POINTS_PER_CHECKOUT, Math.floor((firstCents - MIN_LEFT_CENTS) / DUMMY_CENTS_PER_POINT)));
/** What every points result says: the value is made up and nothing is deducted. */
export const BILT_POINTS_NOTE =
  "demo points value; Bilt staging; points are not actually deducted (needs Bilt's redemption API)";
