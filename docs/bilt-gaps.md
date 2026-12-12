# What's missing from the Bilt Member MCP and Checkout today

This is the bonus answer for the Bilt track. Everything below is something we hit while building **Threshold**, our home-concierge demo (`assistant/`, `npm run demo`). Each item cites the behavior we saw or the exact documentation line. Nothing is speculative. Where we couldn't check something, we say so.

Sources:
- the Member MCP's `tools/list` and real read responses, recorded Dec 11–12, 2026 from a team member's account through `mcp/src/bilt-replay.ts` (the recording is gitignored and not quoted here);
- two real Bilt Checkout staging sessions that we opened with our own line items (one item, then three lines with `redirectOverrides`);
- the Checkout spec at `developers.bilt.com/docs/specs/checkout-sdk.yml`, read Dec 12.

The member data itself stays out of this file.

The demo's UI shows a short version of this list ("What Bilt could add"). It marks an item **seen now** when the current session runs into it again.

---

## 1. Dining search doesn't say what's bookable *(cost us the most agent turns)*

**Observed.**
- `omnisearch` for dinner near the member's home returned 5 merchants, ranked by distance, each with a points offer.
- We checked live availability for three of them, for a party of 5 on a Saturday evening:
  - The two **4X** partner restaurants both returned `success: false`, `error_code: "UNSUPPORTED_PLATFORM"`, with the message "Reservations for this restaurant aren't available through Bilt".
  - The one that **was** bookable (OpenTable, 16 slots) earned **1X**.
- No field on an `omnisearch` result says whether a venue is bookable or on which platform. So "best points offer" and "bookable through Bilt" can only be reconciled by probing venues one at a time. That costs one tool call and one model turn per venue.

**Ask.**
- Add `bookable` and `reservation_platform` to `omnisearch` dining results.
- Or expose an availability-filtered search. The `get_reservation_availability` description already refers to one: "a venue in this turn's `discover_restaurants_with_availability` results". See #4.

## 2. No way to put expiring Bilt Cash to work

**Observed.**
- `get_bilt_cash_info` (`balance_only: true`) returns the balance plus `expiringByMonth`, soonest first. In our test account, several monthly chunks expire over the next year.
- No Member MCP tool redeems or applies Bilt Cash. All 71 tools are reads, except the six writes for dining, fitness and card freeze.
- The Checkout session request (`CreatePaymentRequest`) has no rewards field, and the spec rejects unknown properties with `400`.
- The spec says rewards are applied "by merchant policy": "payment methods, including points", and webhook `allocation` carries `biltCashCents` and `pointsAmount`.
- A hosted session read returns only `amounts.subtotalCents`.

So the agent can tell the member "you have Bilt Cash expiring in March". It cannot tell them whether this cart will use it. Our assistant says exactly that, and doesn't promise anything.

*Not checked:* what Bilt's hosted page offers at payment time. We don't drive Bilt's page.

**Ask.**
- A rewards quote on an open session: how much Bilt Cash and how many points would apply, for which member.
- Or a Member MCP read for "redeemable Bilt Cash at merchant X".

## 3. Writes have no hold, dry run or documented outcome

**Observed.**
- `make_reservation`'s own description says: "The first call books — there is no confirm step on this server." All six writes take effect on the first call.
- The bookable venue's availability came back with `platform_info.open_table.booking_method: "redirect"` and a per-slot `booking_url`. Nothing documents what `make_reservation` does for a redirect platform. It might book, return a link, or fail.
- An agent can't find out without a live write, and we never call writes in testing. Our demo has to show the member the exact request and get an explicit approval, without knowing what the call will do.

**Ask.**
- A `validate_only` / hold step that returns exactly what would be booked, plus a confirmation token.
- Documented result shapes for each `booking_method`.
- An idempotency key on writes.

## 4. Descriptions point at tools that aren't exposed

**Observed.**
- `get_reservation_availability`'s description refers twice to `discover_restaurants_with_availability`.
- `omnisearch`'s `model_guidance` tells the model to "pass these ids to `verify_merchant_offers`".
- Neither tool is in `tools/list` (71 tools). An agent that follows the guidance calls a tool that doesn't exist.

**Ask.** Generate descriptions and guidance from the exposed tool list, or lint them against it.

## 5. Guidance outweighs data

**Observed.**
- Across the 15 read responses we recorded, `model_guidance` was **48.8 KB of 99.8 KB**, about half.
- Some examples:
  - a one-line `UNSUPPORTED_PLATFORM` error carried 3.4 KB of guidance;
  - `get_payment_history_v3` for a member with no payments was 8.3 KB, of which 8.2 KB was guidance;
  - `get_bilt_cash_info` was 6.1 KB, of which 5.1 KB was guidance.
- The same guidance repeats on every call. It costs tokens and latency on every turn of a long conversation. The demo's UI shows the live ratio for the current session.

**Ask.** Ship guidance once, in tool descriptions or an MCP resource, and keep results to data.

## 6. Response envelopes vary

**Observed.**
- `list_my_leases` returns a bare `{"leases": []}`. Every other tool we called returns `{success, data, message, model_guidance}`.
- Inside `omnisearch`, an offer is either a group `{value_type, total_value: "4X", components: [...]}` or a flat `{value_type, value: "1X"}`, and both shapes appear in the same response.
- Our parser handles both (`assistant/src/context.ts`), but every client has to discover this.

**Ask.** One envelope for every tool, and one offer shape.

## 7. One merchant per Checkout client, and no link to the signed-in member

**Observed.**
- The track guide pins the hackathon Checkout client to one merchant. `CreatePaymentRequest` has no merchant field; `merchantCatalogId` only comes back on the session.
- A concierge cart that mixes stores (home goods, then a florist) would need one session per merchant and one payment per session.
- Separately, `integratorCustomerId` is our own string. Our staging sessions opened with an arbitrary value, as the docs say they will when sending our own line items. Nothing in the Member MCP gives a checkout-linkable customer id, so the member's MCP sign-in and their Checkout identity aren't connected.

**Ask.**
- Multi-merchant carts for partner clients.
- A way to hand the signed-in Member MCP member to a Checkout session: a short-lived member token or a linkable id.

## 8. Short-lived tokens on both sides; limits that agents can't see

**Observed.**
- The Checkout token endpoint returned `expires_in: 900`. Member MCP access tokens also last 15 minutes (track guide).
- The demo refreshes the member token every 12 minutes and the Checkout token one minute early. Every member refresh writes the new refresh token back to disk (`mcp/src/bilt-auth.ts`).
- Checkout launch codes last 5 minutes and are single use. A member who opens checkout and comes back later needs a new one. Re-posting with the same `Idempotency-Key` and `orderId` works for that: we checked on staging and got the same session with a new code. The demo does this automatically.
- We never hit the 60 calls/min limit: the demo spaces live calls 1.1 s apart, caps itself at 50/min and caches identical reads for 2 minutes. Even so, nothing in a successful result tells an agent how much budget is left.

**Ask.** Remaining-budget hints in results (or headers), so agents can pace themselves instead of finding out with `[RATE_LIMITED]`.

---

## What worked well

These are worth keeping:
- Opening a hosted session with our own line items worked on the first try.
- The idempotent re-post that re-mints a launch code made "open checkout again" trivial.
- `redirectOverrides` accepted `http://localhost:<port>` URLs.
- Real-time availability with per-slot booking links.
- `expiringByMonth`, which made the Bilt Cash story concrete.
