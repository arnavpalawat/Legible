// DUMMY DATA. Bilt has no API that values or redeems points (docs/plans.md §2), so the points-to-dollars
// idea runs on a made-up rate. Every result built from this says so, in plain words, to the agent and the person.
export const DUMMY_CENTS_PER_POINT = 1.25;
export const DUMMY_LABEL =
  "DUMMY DATA: made-up rate of 1.25 cents per Bilt point for a demo. Not a Bilt valuation, and no points are spent.";

export const pointsToCents = (points: number) => Math.floor(points * DUMMY_CENTS_PER_POINT);
export const centsToPoints = (cents: number) => Math.ceil(cents / DUMMY_CENTS_PER_POINT);
export const usd = (cents: number) => `$${(cents / 100).toFixed(2)}`;
