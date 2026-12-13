# Judging criteria (main hackathon, 30 points)

Source: "EEG Hackathon.pdf", shared Dec 12, 2026.

## Whop API integration (10 points): how much of the work does Whop do?

| Points | What earns it |
|---|---|
| 0 | No working Whop integration. |
| 1–4 | The default integration: a hosted checkout created from your server, plus a `payment.succeeded` webhook that unlocks something. |
| 5–7 | More than the default: embedded checkout, Sign in with Whop, or embedded chat. |
| 8–10 | Whop does a lot of the work: several of these combined, or an app inside Whop. |

## The other four criteria (5 points each)

- **Build & execution:** does it actually work? Did they ship a working demo?
- **Problem & user:** did they build something for a real person with a real problem?
- **How it makes money:**
  - Who pays?
  - How much, and for what? (a pro tier, usage credits, a one-time unlock, or a tip)
  - How will they find customers? (e.g. ads on Whop, campus groups, creators, social)
- **Demo:** in the 3-minute video, did they show the checkout and the unlock working, and explain who it's for?

## Where we stand (Dec 12, 22:30)

| Criterion | What we have | What's missing |
|---|---|---|
| Whop API | Embedded Whop checkout on the web (`@whop/elements`); Whop API behind every store's MCP; promo codes; App Builds to ship fixes (`whopsite/`) | A `payment.succeeded` webhook that unlocks something; Sign in with Whop |
| Build & execution | Store MCP live; the loop; ad-test kit; Bilt tools | Redeploy from `main` (Shah) |
| Problem & user | Creators on Whop whose pages make AI shoppers and people pick the wrong plan | Say it in the first 15 s of the video |
| Money | Legible plans on Whop: Solo $19/mo, Studio $39/mo, Team $99/mo | A clear "who pays, for what, how we find them" in the video and the docs |
| Demo | `docs/demo.md` | Show **checkout → unlock** live |
