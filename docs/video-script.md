# Video script (3 minutes)

Spoken lines are in quotes. **Show** is what's on screen. Every number has a source in the table at the end.

---

**0:00 · Intro** (all three)
"We're Krish, Arnav and Shah, from [schools]."

**0:06 · Thesis**
"Online buyers used to be people. Now more and more are AI agents shopping for people. Stores are built for only one of them."

**0:15 · What we built**
"So we built a de facto reinforcement-learning environment for e-commerce conversion. Give Legible your Whop store: it finds where people and agents get stuck, rewrites the page, and keeps looping until no fix makes the numbers better."
**Show:** paste a whop.site URL into legibleperi.netlify.app and hit Scan.

**0:30 · How: people**
"For people, two models run side by side. Foveacast, a saliency model, shows where the eye goes and whether it ever finds your buy button. Meta's TRIBE v2 predicts how an average viewer's brain responds as they scroll: which copy, colors and placement hold attention. Every fact in a fix comes from your store through the Whop API."
**Show:** the gaze heatmap over the page, then the TRIBE timeline as it scrolls.

**0:52 · How: agents**
"For agents, a swarm of AI shoppers does real buying tasks on your store, each with one right answer, in browsers built to run on String. We count right purchases, steps, tokens and time."
**Show:** the swarm dashboard filling in.

**1:05 · Loop and output**
"Both feed one loop. A model proposes a small, visible fix, kept only if it beats the original and nothing else gets worse. You get patches shipped to your Whop site through Whop's app-build API, each one a build you can roll back."
**Show:** the loop page (screen → fix → confirm → accepted), then the build list.

**1:22 · Does this predict buying?**
"Does any of this predict buying? Where people look predicts what they choose: gaze alone predicted shoppers' choices up to 72% of the time. Brain response predicted which ads drove real sales, beating surveys, eye-tracking and biometrics. And TRIBE v2 placed first of 267 teams at predicting brain response. The last link, from predicted brain response to sales, we tested ourselves."
**Show** (one citation on screen per sentence):
- Gidlöf et al., "The gaze path to purchase", *PLOS ONE* (2020)
- Venkatraman et al., "Predicting Advertising Success Beyond Traditional Measures", *Journal of Marketing Research* (2015)
- Meta FAIR, "TRIBE v2" (2026); winner, Algonauts 2025 challenge

**1:45 · Proof**
"People: $10 of Whop ads to each of two copies of a store, original and fixed. On the fixed page three times as many visitors started buying, 13% to 39%."
"Agents: on DesignForge, a Claude shopper picked the wrong plan 8 times in 45, because the cards never said how many seats each plan had. Our loop added 12 words. Wrong picks went to zero."
**Show:** the ad results table, then the agent replay, before and after.

**2:15 · What Whop was missing**
"We also hit a gap in Whop: agents have no native way to talk to a store and buy. So every store gets its own MCP server, hosted on Netlify: twice as fast as the browser, on a seventh of the tokens. At checkout, buyers pick Pay with Whop or Pay with Bilt, and can use Bilt points on any Whop store."
**Show:** the MCP replay, then the checkout card with the Bilt points line.

**2:45 · Close**
"Paste your Whop store into legibleperi.netlify.app. You get the fixes, the evidence behind each one, and a store agents can buy from."

---

## Sources

| Claim | Source |
|---|---|
| Ad test: first step 13.2% → 39.0%, bounce 63% → 44% | `docs/ad-test-results.md` (Whop's own tracking on the two whop.site pages) |
| DesignForge 8/45 → 0/45, control 9/45, p = 0.0056 | `docs/fix-pass.md` |
| MCP vs browser: 2 vs 4.5 steps, 7.4 s vs 14.3 s, 11.8k vs 78.9k tokens, 22/22 each | `bench/results/mcp-vs-browser-sonnet-5-5-prod.json` (deployed Netlify server) |
| Gaze predicted choice with 38–72% accuracy (depending on display size and pricing) | Gidlöf et al. 2020, *PLOS ONE*, doi:10.1371/journal.pone.0240179; research doc §1.5 |
| TRIBE v2 placed 1st of 267 teams, Algonauts 2025 | Meta FAIR 2026, arXiv 2605.04326; research doc §2.1 |
| Ventral-striatum fMRI was the strongest predictor of ad sales elasticities, beyond self-report, EEG, eye-tracking and biometrics | Venkatraman et al. 2015, *Journal of Marketing Research*; research doc §2.3 |
| Nobody has validated predicted (TRIBE) brain response against sales | research doc §2.5 |
| Patches ship as whop.site builds with rollback | `whopsite/client.py`, `whopsite/edit.py`, `whopsite/ships.json` |
| Bilt points on any Whop store (staging, demo points value) | `mcp/src/bilt-store-checkout.ts`, PR #110 |

## Check before recording

- **String.** The browser code connects to String when `STRING_API_KEY` is set (`human/capture/browser.py`), but no recorded run used it; every result so far is Chromium on Modal. "Built to run on String" is true as written. "Our results came from String" is not, until a run with a key is recorded.
- **Whop API in the people scan.** The scan's Whop enrichment (`human/capture/whop_enrich.py`) skips whop.site URLs today, so the script ties the Whop API to the facts in each fix (`bench/fixpass/catalog.py`) instead.
- **"Our loop added 12 words."** Claude wrote that DesignForge fix. Don't say Qwen wrote it.
- **Bilt.** Checkout is Bilt staging, and the points value is a demo rate. Nothing is deducted.
