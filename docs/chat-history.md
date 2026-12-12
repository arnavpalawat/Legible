# Planning chat history and decision log

This is a condensed record of the planning conversation, Dec 10–11, 2026, between the team lead and Claude. It explains how the idea evolved and why each decision was made. For the current plan, read [`project-context.md`](project-context.md). This file covers how we got there.

Older entries were superseded by later ones. When the two conflict, **the later entry wins**.

---

## 1. Understand the event first

**Ask:** "Ideate a project for the EEG/Bilt hackathon. Understand each track and API first."

**What we researched:**
- **Event:** EEG/HACK, Dec 11–13, 2026, at the Bilt NYC office (837 Washington St).
  - Teams of up to 4. Building starts Friday at 8pm.
  - Devpost submission is due Sunday at 8am, with a 3-minute video.
  - Judges shortlist 10–15 teams from the videos, then judge in person from 10am to 12pm.
- **Sponsors and APIs:**
  - **Whop.** A REST API at `api.whop.com/api/v1` with SDKs `@whop/sdk`, Python and Ruby.
    - Auth: API key, OAuth 2.1, or an embedded iframe app that receives `x-whop-user-token`; `checkAccess` returns admin, customer or no_access.
    - App template: `whopio/whop-nextjs-app-template`, used with Whop's dev proxy.
    - Payments: `inAppPurchase({planId})`. Sandbox at `sandbox.whop.com`, test card 4242.
    - Webhooks follow the Standard Webhooks spec and reject localhost. Payouts need KYC.
    - The docs warn that `verifyUserToken` is not in the current TypeScript SDK.
  - **String (usestring.ai).** A stealth browser reached over CDP at `wss://request.usestring.ai/v1/wss`, driven with Playwright's `connectOverCDP`.
    - Options: proxy, countryCode, solveCaptcha.
    - `POST /v1/fetch` extracts data to a `jsonSchema`; there is also `/v1/search`.
    - Bearer auth, about $1–5 of trial credit. Sessions last up to 30 minutes, with a 5-minute idle timeout.
  - **Netlify.** AI Gateway, Functions (including background and scheduled), Edge Functions, Blobs, Database, Async Workloads, Identity.
  - **Bilt.** Rent and mortgage rewards plus the Bilt card. No public API found.
  - **Vert.** A NYC studio that builds consumer apps.
  - **Peri.** Only a holding page; what the company does is unverified.

## 2. The starting idea: neuro AI for creatives and pages

**Ask:** "Build something like Presonance: use neuro AI to map creatives or website pages to the brain to optimize their effect."

**Research: Meta TRIBE v2.**
- **What it does:** predicts fMRI responses (T × 20,484 cortical vertices) from video, audio and text.
- **Encoders:** LLaMA 3.2-3B, V-JEPA2-Giant, Wav2Vec-BERT.
- **Hardware:** about 28–32 GB of GPU memory; the weights are about 22 GB.
- **License:** CC BY-NC.
- **Limits:** cortex only, predicts an average person, and was never validated against conversions.

**Decision:** use TRIBE as a *predicted response*, never as mind reading.

## 3. Pivot: flip the retention loop

**Ask:** "Could we flip the retention loop: improve customer retention by building optimal flows?"

**Outcome:** we separated in-session drop-off (a funnel) from retention over multiple days. We found that Whop already has real retention data: the funnel metric, cancellation reasons and cohorts.

## 4. How the Whop API integration works

All of these were verified against Whop's OpenAPI spec.
- `GET /memberships?status=canceled` (`member:basic:read`). Fields: `canceled_at`, `cancel_option`, `cancellation_reason`, `cancel_at_period_end`, `most_recent_action`.
- `GET /stats/time_series/funnel` (`stats:read`). Ordered `steps` (2–10), a `conversion_window`, and an `event_type` such as page_view (including Whop store views) or checkout_start.
- `GET /stats/{metric}/cohorts` (`stats:read`): by day, week or month.
- `POST /notifications` (`notification:create`).
- `/webhooks` (`developer:manage_webhook`). Events include:
  - `membership.activated`, `membership.deactivated`
  - `membership.cancel_at_period_end_changed`, `membership.trial_ending_soon`
  - `payment.succeeded`, `payment.failed`
- `/checkout_configurations` returns a `purchase_url`.
- `/products`, `/plans`, `/reviews` and `/experiences` exist. Their permission scopes are not checked yet.

**The concept at this point:** a Whop dashboard app.
1. Funnel and churn data show *where* people drop off.
2. String records the page as a video.
3. TRIBE predicts the response, which explains *why*.
4. An LLM rewrites the page and the new version is scored again.
5. We charge through a Whop plan.

## 5. Track-by-track evaluation (first pass)

- Whop: strong. It is the anchor track.
- Forward Deployed: strong, if we can find a real creator.
- String: medium.
- Netlify: supporting.
- Grand Prize: possible.
- Consumer track: ruled out, because ours is a business product. **Later superseded:** that track became Best UI/UX, which we are eligible for.

## 6. Team brief and outreach

- We wrote a team brief: [`team-brief.md`](team-brief.md), also published as a shared Claude Doc. It covers only the page-scoring version of the idea.
- We wrote an outreach brief for "Instinct", the team's outreach agent, so it can find Whop creators and book 15-minute calls: [`instinct-outreach.md`](instinct-outreach.md).
  - Rules: honest that we are students, no mind-reading claims, public business emails only, one follow-up at most, an opt-out line in every email.
  - A human approves sample emails before any batch is sent.

## 7. Bilt track: "an MCP for POS"

**Ask:** "Our idea for the Bilt track is essentially an MCP for POS. How do we best incorporate it?"

**Answer:** the brain scoring adds nothing for a POS system, but an MCP can be the data layer underneath the product. Square and Shopify already ship MCP servers, so we need a sharper angle than "an MCP for POS".

## 8. Prizes rechecked

**The user's correction:** "Bilt is $1,500." We rechecked the tracks page on Dec 11:
- Grand Prize: $3,500.
- **Bilt Track:** $1,500, judged by Bilt's CTO and engineers. The challenge was listed as "announced soon".
- Whop: $1,000 / $750 / $250.
- Best UI/UX (Vert): $600 / $400. It replaced the Consumer App track and has no retention-loop rule.
- String: dinners only.
- Netlify: $500 for first and second.

## 9. A matrix of how well the idea fits each track

| Track | Fit (of 5) | Extra work | Odds (of 5) | Verdict |
|---|---|---|---|---|
| Whop | 5 | none | 4 | Anchor |
| Grand Prize | 4 | low | 2–3 | Go for it |
| Forward Deployed | 4 with a real creator, 1 without | medium | 3 | Worth it |
| Bilt | depends | medium | ? | Decide once the challenge is known |
| UI/UX | 3 | medium | 2 | Enter, but don't target it |
| String | 3 | low | 3 | Free entry |
| Netlify | 2 | low | 2 | Free entry |

## 10. "Bilt's MCP": which one?

**From the organizers:** the Bilt Track is "best use of Bilt's MCP".

**What we found:** the only public "Bilt MCP" belongs to **bilt.me**, an AI app builder.
- Server: `mcp.bilt.me/mcp`, with 11 tools for building projects.
- GitHub org: `buildingapplications`.
- We found no link to **Bilt Rewards** (bilt.com), the host company.

Later, the user said the track is "best use of MCP and SuperPOS software", with details to come. **Current state:** Bilt is a placeholder adapter until those details arrive.

## 11. The big expansion: two visitors, people and agents

**The user's brainstorm, condensed:**
- **People (TRIBE v2).** Two parts:
  1. How the website looks: its appeal.
  2. How a person moves through it: is the flow easy?
- **Agents.**
  - Let stores *build* an MCP easily. Shopify does this for its stores; Whop does not.
  - Agents that don't use MCP fall back to the browser. The user called this "agent-to-agent".
  - **Benchmark it** the way Shopify did: success, turns, tokens and time. Turns matter most.
  - **Model the "agent brain"** the way TRIBE models the human brain. Use an open-weight model such as Qwen and look at how its layers react to the page, to explain *why* the agent chose one option over another.
  - **Reverse-engineer** what inputs a page needs.

**Claude's response, corrections and decisions:**
- **TRIBE does not show where people look.** It shows *when* engagement changes. To get "where", add a UI saliency model.
- **Shopify's published comparison:** WebMCP versus browser automation was 2.7× faster, 58% cheaper, and succeeded 60/60 times against 56/60. These are Shopify's own numbers. Our version is **WhopBench**.
- **Terminology:** "agent-to-agent" usually means an agent protocol such as A2A. The user most likely meant browser fallback, which we assume until told otherwise.
- **Agent brain:**
  - Attribution produces the heatmap picture.
  - **Removal tests are the proof:** delete an element and see whether the decision flips.
  - The model's stated reasoning is a lead, not proof.
  - What we see in Qwen's internals may not carry over to other models. So use Qwen to find candidate causes, then confirm them with benchmark behavior on closed models.
- **Reverse engineering:** search over *readable* edits. Never use gradient or optimized-text attacks: on text they become prompt injection, they don't carry over to other models, and judges would see an exploit.
- **Success comes first** in the benchmark metrics, then turns, tokens and time.

## 12. Final scope

**Ask:** "Don't think about time. Explain the entire product, the pitch, the app and the stack, and write a context file for other Claude sessions."

**Result:** [`project-context.md`](project-context.md), the source of truth. It covers:
- the product, working name "Legible"
- five modules
- seven app screens
- the architecture and stack
- the data model
- a 3-minute pitch script
- talking points for each judge
- risks
- open questions

## 13. Reframe: a benchmark for agents and people across ecommerce

**The user's framing:** "essentially a benchmarking tool for agents and humans across ecommerce."

**Decisions:**
- Position the product as a cross-platform benchmark ("Lighthouse for agentic commerce"), with platforms as adapters.
- Whop stays the flagship. It is the deepest integration, because the Whop rubric gives 8 of 25 points to API depth.
- Shopify is a comparison point, since its stores already have MCP.

## 14. The official Bilt Track guide arrives

**Source:** the organizers' PDF, plus https://mcp.bilt.com/docs.

**The real challenge:** build a working slice of a Bilt product that doesn't exist yet, using the **Bilt Member MCP** (production, real accounts) and **Bilt Checkout** (staging, one merchant, guest only).
- **Judged on:** a real member problem, working end to end, and whether Bilt would build it.
- **Bonus:** naming what the MCP or Checkout is missing.

**Superseded:** the "SuperPOS"/POS guess and the bilt.me question.

**Plan:**
- An agentic shopping assistant (move-in kitchen under $300, plus dinner nearby) that goes from Member MCP context to a cart in Bilt Checkout.
- The benchmark across models is the proof, and it produces the gap report for the bonus.

**Constraints:**
- The six write tools are mocked during benchmark runs.
- Record-and-replay keeps us under 60 calls per minute.
- Tokens expire after 15 minutes.

**Secrets:** the PDF contains a staging client secret. It stays out of the public repo, in `.env.local` only.

Details: [`bilt-track.md`](bilt-track.md).

## 15. Open questions as of this log

See `project-context.md` §10:
- Bilt: which teammate's account to use, and what Checkout's pinned merchant sells
- whether "agent-to-agent" meant A2A or browser fallback
- team roles
- which saliency model and which Qwen variant
- Whop sandbox stats and scopes
- who Peri is
- the final product name
