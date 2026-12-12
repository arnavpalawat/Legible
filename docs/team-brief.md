> **Superseded in part.** This is the earlier brief covering only the human-side page scoring. The current plan, which adds the agent side (store MCP, WhopBench, agent brain), is in [`project-context.md`](project-context.md).

# Team brief: neuro-AI funnel optimizer for Whop creators

Dec 10, 2026

## The idea

We build a Whop app that tells creators *where* buyers drop out of their store and suggests *why*, using a brain-response model. Whop's own analytics give us the real drop-off point. A browser records that page as a video. Meta's TRIBE v2 model predicts how a viewer's brain responds to it over time. An LLM rewrites the weak step, and we re-score it to show the improvement.

The one-line pitch: **analytics show where people leave; the brain model suggests why; we hand back a better version.**

## Who it's for

Our user is a **creator who sells memberships on Whop** (a course, a community, a paid group). Their income depends on two numbers: how many store visitors buy, and how many members cancel.

- Whop already shows them *that* visitors drop off and members cancel.
- It does not tell them *why* a page loses people, or what to change.
- Neuromarketing tools that answer this (for example [Neurons](https://neuronsinc.com/predict)) are built for big brands and priced for them.

We give a small creator that answer inside the dashboard they already use.

## How it works

```mermaid
flowchart LR
    subgraph Whop["Runs in Whop"]
        A["Creator opens our app<br/>inside their Whop dashboard;<br/>buys scan credits in-app"] --> B["Pull Whop data<br/>funnel: view, checkout, paid<br/>cancellations and reasons"]
        B --> C["Pick the weakest step<br/>the biggest drop in the funnel,<br/>for example the store page"]
    end
    subgraph Loop["Our analysis loop"]
        D["String records it<br/>stealth browser scrolls the<br/>page and saves a video"] --> E["TRIBE v2 scores it<br/>predicted brain response<br/>over time, on a rented GPU"]
        E --> F["LLM rewrites it<br/>new headline, copy and layout<br/>for the weak moments"]
        F -- "re-record and re-score<br/>the rewritten page" --> D
    end
    C --> D
    F --> G["Results to the creator<br/>before/after curves in the<br/>dashboard, Whop notification"]
    style E stroke-width:3px
```

The top group runs in Whop; the bottom group is our analysis loop, which repeats until the rewritten page scores better. Only the TRIBE step needs a large GPU.

## Tracks we're entering

One project can enter any number of tracks. Whop is our anchor. Prizes below were rechecked on Dec 11 ([tracks](https://hack.nyueeg.org/tracks/)); the Bilt challenge is best use of Bilt's MCP (confirmed by organizers).

| Track | Fit | What wins it for us | Prize |
| --- | --- | --- | --- |
| Grand Prize | Possible | A clear 3-minute video: brain map over a real page, the rewrite, the map improving. Judged by EEG and a guest judge. | $3,500 for 1st; top performers get Bilt interviews |
| Bilt Track | Medium to strong, depending on which MCP | Organizers confirmed the challenge is best use of Bilt's MCP; judged by Bilt's CTO and engineers. Which MCP is unconfirmed. If it is a new Bilt Rewards server (rent, rewards, merchants), it becomes a second data source next to Whop for the retention story. If it is the [bilt.me app builder](https://bilt.me/docs/api-reference/overview), it does our rewrite step: it rebuilds the page with our fixes, then we record and re-score it. Either way our core is an agent that calls MCP tools, so Bilt's is one more tool. | $1,500 for 1st |
| Best Use of Whop | Strong | Depth: an installed app, payments, memberships, webhooks, notifications (8 of 25 points). A real creator as the user. "$19/mo" as the business model. Judged by Whop's university team. | $1,000 / $750 / $250, interview for 1st |
| Forward Deployed (Peri) | Strong if we find a real business | Consult a real Whop creator (or a local merchant near Bilt, if Bilt's MCP is about merchants); submit their name, role and evidence (screenshot, photo or quote). | Top 3 meet hiring teams at Peri's partners |
| Best UI/UX (Vert) | Possible | Replaced the Consumer App track and has no retention-loop rule, so we are eligible. Needs a polished dashboard. Judged by Vert's co-founder and CTO. | $600 / $400, interview with Vert |
| Best Use of String | Medium | Record flows with String's browser; also scan competitor pages that block bots, so the stealth browser is actually needed. | Dinners: any restaurant (1st), Sunn's (2nd), La Palapa (3rd) |
| Netlify | Supporting | Host the app; background functions for scans, scheduled functions for churn polling, Blobs for results. | $500 for 1st and 2nd |

Submissions close **8:00am Sunday** on Devpost with a 3-minute demo video. Judges shortlist 10 to 15 teams from the videos, so the video decides whether we get judged in person.

## How we use Whop

Whop does three jobs for us: it is where our users live, where our data comes from, and how we get paid. Endpoints below were checked against Whop's [OpenAPI spec](https://api.whop.com/api/v1/openapi.json); see the [developer docs](https://docs.whop.com).

**Where users live.** Our app runs as an iframe in the creator's Whop dashboard. Whop sends a user token in the `x-whop-user-token` header; our server verifies it and calls `checkAccess`, which must return `admin` for that company.

**Where data comes from.**

| Need | Endpoint | Permission |
| --- | --- | --- |
| Where buyers drop off | `GET /stats/time_series/funnel` with ordered `steps` (store page view, checkout start, `payment.completed`) | `stats:read` |
| Who cancelled, and why | `GET /memberships?status=canceled`: `canceled_at`, `cancel_option` (reason picked), `cancellation_reason` (free text) | `member:basic:read` |
| Retention over time | `GET /stats/{metric}/cohorts` by day, week or month | `stats:read` |
| Live churn signals | Webhooks: `membership.deactivated`, `membership.cancel_at_period_end_changed`, `membership.trial_ending_soon`, `payment.failed` | `developer:manage_webhook` |

**How we get paid.** We list our own product on Whop (a monthly plan or scan credits).

- `inAppPurchase({ planId })` opens Whop's payment modal inside our iframe.
- A `payment.succeeded` webhook adds credits; `membership.deactivated` removes access.
- `POST /notifications` (`notification:create`) tells the creator when a scan is done.

**Setup.** Start from the [whop-nextjs-app-template](https://github.com/whopio/whop-nextjs-app-template), run it through Whop's dev proxy, and build in the sandbox at `sandbox.whop.com` (separate accounts and keys; test card 4242…). Webhooks reject localhost URLs, so we need a tunnel or a Netlify deploy.

## Scope for the weekend

We have about 36 hours and four hard systems, so we build the Whop side live and pre-compute the brain-model runs.

**Live and polished in the demo**

- Whop dashboard app with token check and admin gating
- Real funnel and churn data, charted
- One store page analyzed end to end: recorded, scored, rewritten, re-scored
- Our own paid plan, `inAppPurchase`, `payment.succeeded` webhook, a notification

**Pre-computed before judging**

- TRIBE v2 runs on the before and after pages (each run needs a large GPU and takes real time)

**Mentioned as next steps only**

- Multi-step flows (checkout, onboarding), competitor scanning, cohort views

## Risks and how we talk about the science

The biggest risk is overclaiming. TRIBE v2 predicts an *average* person's fMRI response across the cortex; nobody has shown that this predicts purchases or churn. A judge will ask.

**What we say:** "Whop's data shows where people leave. The model predicts which parts of the brain the page engages over time, such as visual and language areas, and suggests why that step loses people. The creator A/B tests the fix."

**What we never say:** "This page makes people buy" or "we read customers' minds."

| Risk | Why it matters | Our plan |
| --- | --- | --- |
| GPU | TRIBE v2 needs about 28–32 GB of GPU memory and about 22 GB of model weights ([tutorial](https://www.datacamp.com/tutorial/tribe-v2-tutorial)) | Rent an A100 or H100 and run it once before Friday |
| License | Weights are CC BY-NC, non-commercial ([Meta](https://ai.meta.com/blog/tribe-v2-brain-predictive-foundation-model/)) | Fine for a demo; say a paid product would use a licensed or self-trained model |
| Empty sandbox | A test store has no traffic, so no funnel or churn data | Seed it with our own visits and test purchases, or use a real creator's store |
| Whop auth | Docs warn `verifyUserToken` is missing from the current TypeScript SDK | Check the template's auth code first thing |
| Unverified | Whether app webhooks fire for every installing company; whether funnel steps cover Whop store pages without the pixel | Test Friday night; fall back to polling memberships on a schedule |
| Scope | Four systems in 36 hours | Hold to the scope above |

## Before Friday

- [ ] Rent a GPU and get TRIBE v2 producing output on one short video
- [ ] Create a Whop sandbox account and an app with `member:basic:read`, `stats:read`, `notification:create`, `developer:manage_webhook`
- [ ] Clone the Whop Next.js template and see it load inside our test Whop
- [ ] Claim Whop student credits at [edu.whop.com/students](https://edu.whop.com/students)
- [ ] Get a String API key and record one page with Playwright over their browser ([docs](https://docs.usestring.ai/browser/overview))
- [ ] Find a Whop creator willing to talk to us on Friday night (for Forward Deployed)

**Open questions for the team**

- Who owns which system: Whop app, String recording, TRIBE pipeline, demo video?
- Has anyone run a large model on a rented GPU before?
- Do we know a creator who sells on Whop?

**To ask organizers at kickoff:** which Bilt MCP the track uses (the bilt.me app builder or a new Bilt Rewards server) and whether we can get docs or a key before 8pm, and who judges Forward Deployed.
