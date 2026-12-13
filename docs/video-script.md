# Video script (3 minutes)

Spoken lines are in quotes. **Show** is what's on screen. Every number has a source in the table at the end.

---

**0:00 · Intro** (all three)
"We're Krish, Arnav and Shah, from [schools]."

**0:08 · Thesis**
"Online buyers used to be people. Now more and more of them are AI agents shopping for people. Stores are built for only one of them."

**0:18 · What we built**
"So we built a de facto reinforcement-learning environment for e-commerce conversion. You give Legible your Whop store. It measures where people and where agents get stuck, rewrites the page, and keeps looping until no fix it tries makes the numbers any better."
**Show:** paste a whop.site URL into legibleperi.netlify.app and hit Scan.

**0:35 · How: people**
"For people, two models run at the same time on your page. A saliency model, Foveacast, handles the mechanical side: where the eye goes in the first one, three and seven seconds, and whether it ever lands on your buy button. Meta's TRIBE v2 handles the qualitative side: it predicts how an average viewer's brain responds as they scroll, so we can see which copy, colors and placement hold attention and which lose it. The facts in every fix (plans, prices, seats) come straight from your store through the Whop API."
**Show:** the gaze heatmap over the page, then the TRIBE timeline as it scrolls.

**1:00 · How: agents**
"For agents, we send a swarm of AI shoppers to do real buying tasks on your store, each with one right answer, like the cheapest plan for a three-person team. They browse in real browsers, built to run on String, so they see your store exactly the way an agent out on the web does. We count whether they buy the right thing, how many steps it takes, and the tokens and time it costs."
**Show:** the swarm dashboard filling in.

**1:20 · The loop**
"Both signals feed one loop. A model proposes a small, visible fix, the same text for people and agents. We test it against the original, and it's kept only if the numbers prove it, a control doesn't move, and nothing else gets worse."
**Show:** the loop page: screen → fix → confirm → accepted.

**1:35 · What you get**
"What you get is a set of patches to your Whop site. We ship them through Whop's own app-build API, so every change is a new build you can roll back in one click."
**Show:** the before and after page, and the build list.

**1:45 · Is it real?**
"Fair question: are these just made-up changes? The models aren't ours. Foveacast is trained on real eye-tracking from 62 people looking at almost 2,000 interfaces. TRIBE v2 comes from Meta's research lab, trained on 450 hours of brain scans, and it won the 2025 Algonauts brain-modelling competition against 267 teams. A decade of research shows brain response predicts which ads work better than people's own ratings. But nobody has shown predicted brain response predicts sales, so we tested it ourselves."

**2:05 · Proof**
"People: we ran $10 of Whop ads to each of two copies of a store for a few hours, the original page and our fixed page, with the same ad and audience. On the fixed page, three times as many visitors took a first step toward buying, 13% to 39%, and bounce fell from 63% to 44%."
"Agents: on DesignForge, a Claude shopper buying for a three-person team picked the wrong plan 8 times out of 45, because the plan cards never said how many seats were included. Our loop added 12 visible words. Wrong picks went to 0 out of 45."
**Show:** the ad results table, then the agent replay, before and after.

**2:30 · What Whop was missing**
"Building this, we hit a gap in Whop: there's no native way for an agent to talk to a Whop store and buy. So every store that scans with Legible gets its own MCP server, hosted on Netlify. Agents find it from a link on the store's site. Against the browser it's twice as fast and uses about a seventh of the tokens. And at checkout the buyer picks Pay with Whop or Pay with Bilt, and can put their Bilt points toward any Whop store."
**Show:** the MCP replay, then the checkout card with the Bilt points line.

**2:50 · Close**
"Paste your Whop store into legibleperi.netlify.app. You get the fixes, the evidence behind each one, and a store that agents can buy from."

---

## Sources

| Claim | Source |
|---|---|
| Ad test: first step 13.2% → 39.0%, bounce 63% → 44% | `docs/ad-test-results.md` (Whop's own tracking on the two whop.site pages) |
| DesignForge 8/45 → 0/45, control 9/45, p = 0.0056 | `docs/fix-pass.md` |
| MCP vs browser: 2 vs 4.5 steps, 7.4 s vs 14.3 s, 11.8k vs 78.9k tokens, 22/22 each | `bench/results/mcp-vs-browser-sonnet-5-5-prod.json` (deployed Netlify server) |
| Foveacast: MSI-Net trained on UEyes, 62 people, 1,980 interfaces | `human/research/saliency-tribe-consumer-behavior.docx` §1.3–1.4 |
| TRIBE v2: Meta FAIR, 451.6 h fMRI, Algonauts 2025 winner of 267 teams | same doc, §2.1–2.2 |
| Brain response beats self-report at predicting ad success | Venkatraman et al. 2015, same doc §2.3 |
| Nobody has validated predicted brain response against sales | same doc, §2.5 |
| Patches ship as whop.site builds with rollback | `whopsite/client.py`, `whopsite/edit.py`, `whopsite/ships.json` |
| Bilt points on any Whop store (staging, demo points value) | `mcp/src/bilt-store-checkout.ts`, PR #110 |

## Check before recording

- **String.** The browser code connects to String when `STRING_API_KEY` is set (`human/capture/browser.py`), but no recorded run used it; every result so far is Chromium on Modal. "Built to run on String" is true as written. "Our results came from String" is not, until a run with a key is recorded.
- **Whop API in the people scan.** The scan's Whop enrichment (`human/capture/whop_enrich.py`) skips whop.site URLs today, so the script ties the Whop API to the facts in each fix (`bench/fixpass/catalog.py`) instead.
- **"Our loop added 12 words."** Claude wrote that DesignForge fix. Don't say Qwen wrote it.
- **Bilt.** Checkout is Bilt staging, and the points value is a demo rate. Nothing is deducted.
