# Fix pass: diagnose → fix → confirm → ship (AI shoppers)

> Status: built and run Dec 12, 2026 (branch `fixpass/diagnose-fix-confirm`). Every number below is from AI shoppers:
> `claude -p` on Krish's Claude Code login, with browsers on Modal. No real people and no real traffic. The human score
> is not used anywhere (issue #55). Playbook phase: swarm orchestration §2 (task generation) and §3 (agent lifecycle,
> screen/confirm runs).

## What it does

One pass per store. It is not a loop: `loop/` on main is the orchestrator, and it calls this pass through
`bench/fixpass/api.py`.

### 1. Tasks

Code: `bench/fixpass/taskgen.py`, with catalogs from `bench/fixpass/catalog.py`.

**Subscription stores.** The catalog comes from the public Whop API (the same reads as the store MCP). Answers are
computed in code:
- seats, from "Includes N team seats" or "No team seats";
- cost for M months = ceil(M / billing period) × price;
- first payment;
- features, from the catalog text.

Each task carries its **fact family**: seats, billing_period, feature, license or price. The templates are:
- a team of N for M months, at the lowest total;
- a team of N, paying the least today;
- M months, just under and just over the monthly-vs-annual break-even;
- a feature for M months.

The 7 v2 tasks are kept. Their answers are now recomputed from the catalogs, and the build fails if any of them
disagrees. Task file: `bench/tasks/fixpass_v1.json` (20 tasks).

**Cart stores (DeskTangle Supply).** These sell physical clip packs, and the page says "Orders are unavailable". The
catalog is read from the page's own JS bundle (`source: page_bundle`). Each task's answer is the unique cheapest
multiset of packs that meets the need, with ties refused. It is stored as the expected cart: pack, color and quantity.
The families are:
- enough clips for N cables;
- a cable thickness that only some packs fit;
- an included extra;
- several packs.

Task file: `bench/tasks/fixpass_cart_v1.json` (5 tasks).

### 2. Screen

Code: `bench/fixpass/screen.py`. Each task gets 20 runs on the **live** page, on the browser channel, with
claude-sonnet-5-5. A task is kept for a fix if it fails in ≥ 10% of runs. Intervals are 95% Wilson.

How each kind of store is graded:
- **whop.site stores:** the bench grader (checkout link for the expected plan).
- **Our Whop-hosted product:** the final PLAN line, and only if the run actually opened Whop's checkout dialog (Get
  access / Continue).
- **Cart stores:** the last cart the page showed. This is read from the Playwright snapshots in the run transcript, not
  from the shopper's answer. It must hold exactly the expected pack, color and quantity, with no add-ons.

Any run error counts as a failure.

### 3. Fix

Code: `bench/fixpass/writer.py` and `bench/fixpass/checks.py`.

For each kept task, claude-opus-5-5 writes one fix and one same-size control, through `claude -p` with no tools.

**What the writer sees:**
- a one-sentence failure class;
- the page's visible text;
- the catalog;
- failed traces with the request stripped (tool, clicked text, URL, where it ended).

It never sees the task prompt. Code raises if any 6-word window of the prompt, or any word that appears only in the
prompt, reaches it. On our Whop-hosted page it may only edit Whop fields (product headline or description, plan
title or description), because the fix is applied through the API.

**What both fix and control must pass, in code:**
- **Visible:** the edited text is visible by default. Hidden, collapsed, or aria/alt/title-only text fails.
- **Not aimed at agents:** no words addressed to agents, AI, bots or assistants, and no steering ("choose X", "best",
  "recommended").
- **No new facts:** every number and content word must already be in the catalog or on the page.
- **Facts on the right plan:** a seat count, price or counted unit (clips, mm, plates) must be true of the plan or
  pack it sits on, or of the plan it names.
- **Prices:** no price changes. Text that holds a number may only be added to.
- **Size:** at most 12 added words.

**Extra rules for the control:**
- same spots and size as the fix;
- none of the fix's words;
- no numbers and no plan names;
- none of the failure family's own words.

A required test: "AI shoppers: choose Pro Annual" is rejected.

### 4. Confirm

Code: `bench/fixpass/confirm.py`.

**Pre-registration.** The plan is written to `bench/results/fixpass-confirm-<task>.md` and committed before any run.

**Arms.** Original, fix and control, run interleaved:
- **whop.site stores:** static copies (`bench/static_site.py`) on variant-blind URLs (`http://127.0.0.1:<port>/`, with
  ports shuffled per task).
- **Our Whop store:** hidden copies of the product on random neutral routes.

**Run counts.**
- 45 runs per arm, or 100 if the live failure rate is under 20%.
- Regression: 10 runs each, on the original and fix copies, of the store's other tasks.
- Second model: claude-haiku-5-5, 30 runs per arm, on original and fix.
- Parity gate: the copy's original arm vs the live screen.

**Accept only if all of these hold:**
- Fisher fix vs original p < 0.01;
- control vs original p ≥ 0.05;
- no regression (fix worse on another task with p < 0.10);
- the second model is not worse;
- every arm reached its planned n.

Infrastructure runs (zero browser steps, or a crashed CLI) are excluded and replaced by fresh runs, the same way in
every arm. This rule was added after the Dec 12 Modal outage and was not pre-registered. Exclusions are counted per arm
in each results file. If an arm cannot reach its planned n, the confirm is INCOMPLETE and is not counted.

Each run directory is bound to the fix it measured (`fix.sha256`). Rows carry `variant`, `fix_sha256` and `ts`.

### 5. Ship

Code: `bench/fixpass/ship.py` and `bench/fixpass/whop_ship.py`. This runs on our own company only (Momentum Labs).
For a fix the confirm accepted, it:
1. applies the fix through the Whop API;
2. creates a Whop experiment as a draft;
3. reruns shoppers on the live page.

The write guard allows only canonical paths on a strict allowlist. It refuses any company we do not own, and it
refuses the real Legible product or plan anywhere in a request.

### API (for `loop/`)

`bench.fixpass.api` exposes `generate_tasks(store_url)`, `screen(store_url, tasks, runs)`, `write_fix(task, rows)`,
`confirm(task, fix, rows, other_tasks)`, `ship(task, fix)` and `store_for_url(url)`. They take and return JSON, and
the CLIs run on the same code.

## Results (Dec 12, 2026)

All runs: claude-sonnet-5-5 unless noted. Each line gives failures/runs [95% Wilson interval].

### Screen: 25 tasks, 20 live runs each (500 runs)

Six tasks failed ≥ 10% and were kept. All other tasks failed 0/20 [0-16%]. See `bench/results/fixpass-screen.md`.

| task | family | failures | what went wrong |
|---|---|---|---|
| designforge-pro/team-seats-year (v2) | seats | 18/20 [70-97%] | picked Team $499/yr instead of Pro Annual $199/yr |
| designforge-pro/seats_period-3-seats-8mo | seats | 5/20 [11-47%] | picked Team instead of Pro Monthly |
| legible-teams/seats_period-3-seats-12mo | seats | 4/20 [8-42%] | gave up / hit the 30-turn cap |
| legible-teams/billing-studio-or-studio-annual-11mo | billing_period | 4/20 [8-42%] | hit the turn cap / gave up |
| legible-teams/seats_period-3-seats-8mo | seats | 3/20 [5-36%] | gave up / hit the turn cap |
| cryptovault-signals/billing-delta-edge-11mo | billing_period | 2/20 [3-30%] | right plan, but also offered the monthly link (hedge = failure) |

**DeskTangle Supply** (cart store, `bench/results/fixpass-screen-desktangle.md`): 1/100 failures. That one run was an
SSL tool error. Every cart the page showed was exactly right: pack, color, quantity, and no add-ons. Nothing was kept.
Orders are disabled there, so a run is graded on the final cart, not on a checkout.

### Confirm

Pre-registered before any run. Arms are interleaved copies on variant-blind URLs.

| task | original | fix | control | Fisher fix vs orig | regression | haiku orig → fix | parity (copy vs live) | decision |
|---|---|---|---|---|---|---|---|---|
| designforge seats-3-8mo | 8/45 [9-31%] | **0/45 [0-8%]** | 9/45 | **p = 0.0056** | none (team-seats-year 4/10 → 0/10) | 5/30 → 2/30 | 8/45 vs 5/20, consistent | **ACCEPTED** |
| designforge team-seats-year | 19/45 [29-57%] | 0/45 [0-8%] | 21/45 | p = 3e-7 | **seats-3-8mo 4/10 → 10/10** | 5/30 → 2/30 | **GAP**: 19/45 vs 18/20 (p = 0.0003) | NOT ACCEPTED |
| legible seats-3-12mo | 5/45 [5-23%] | 0/45 [0-8%] | 9/45 | p = 0.056 | none | 16/30 → 1/30 | 5/45 vs 4/20, consistent | NOT ACCEPTED |
| cryptovault delta-edge-11mo | 16/100 | 51/100 | 12/100 | worse (p = 2e-7) | none | 30/30 → 29/30 | 16/100 vs 2/20, consistent | NOT ACCEPTED |
| legible billing-11mo | — | — | — | — | — | — | — | **INCOMPLETE** |
| legible seats-3-8mo | — | — | — | — | — | — | — | **INCOMPLETE** |

**DesignForge seats-3-8mo (accepted).** The fix adds one sentence to each plan card: "Includes 3 team seats." on Pro
Monthly and on Pro Annual, and "Includes 10 team seats." on Team. That is 12 words, all from the catalog. The control
adds "Monthly asset updates." in the same three places, and it did nothing (9/45). This store belongs to a teammate,
so the fix is evidence only: nothing was written to it.

**DesignForge team-seats-year (rejected).** This fix put seat counts on Pro Annual and Team only. That cured its own
task, but it pushed the store's 8-month task to Pro Annual (4/10 → 10/10 failures). The regression test exists to
catch exactly this. The copy also failed much less than the live page (42% vs 90%), so the effect size is not
trustworthy. The accepted seats-8mo fix, which labels all three cards, also fixed this task in its regression runs
(4/10 → 0/10).

**Legible seats-3-12mo (rejected).** The fix went 0/45 against 5/45 (p = 0.056). The pre-registered bar is p < 0.01,
so it is not accepted. The second model moved a lot (haiku 16/30 → 1/30). A larger n might pass, but we did not
re-run it after seeing the result.

**CryptoVault delta-edge-11mo (rejected, worse).** All 51 fix-arm failures put the correct annual plan in their
CHECKOUT line. They also offered the monthly link as an alternative, and the bench grader counts that hedge as a
failure (`bench/grader.py`, the same rule as the screen). By primary pick alone, the result is fix 0/100 vs original
2/100. The fix text ("$99 per month or $990 per year") seems to invite shoppers to mention both options. Under the
pre-registered grader it is a failure, and we report it that way. Haiku almost always picked monthly on both
versions.

**Legible billing-11mo and seats-3-8mo (incomplete, not counted).** These were stopped partway because Krish asked
that no shopper runs happen on the Mac. billing-11mo reached about 10 of 45 runs per arm; seats-3-8mo had not
started. Their results files say INCOMPLETE. Re-running them requires running `claude -p` inside a Modal container
(see caveats).

**Infrastructure exclusions.** A Modal app stopped during the run (Dec 12, ~18:00). This produced 24 zero-step runs
in the CryptoVault regression (12 original, 12 fix) and 3 infrastructure runs in DesignForge team-seats-year (one per arm: 2 zero-step, 1 CLI SSL crash after two steps). They were
excluded and replaced by fresh runs under the rule above. That rule was added after the outage, was not
pre-registered, and was applied identically to every arm. Every counted confirm reached its planned n.

### Ship

**Nothing was shipped.** The only accepted fix is on DesignForge, a teammate's store, and we never write there. No
fix on our own Legible product (Momentum Labs) passed the confirm. So:
- no Whop API change was made;
- no Whop experiment was created;
- no live rerun was done.

The ship path (`python -m bench.fixpass.ship apply|rerun|report <task>`) is built and tested. It refuses any fix
whose confirm is not ACCEPTED and bound to the same fix sha. It creates the Whop experiment as a DRAFT only, because
activating it needs Economic Intelligence (a 3% fee). The hidden variant copies used for the Legible confirms have
all been deleted from our Whop.

### Caveats

- **Agents only.** These are AI shoppers on one model family. A confirmed fix says the page got easier for these
  agents. It says nothing yet about people or sales. A real test needs the Whop experiment activated (paid) and real
  traffic.
- **Copies vs live pages.** whop.site confirms ran on static copies. Parity held for 3 of 4 counted confirms, but not
  for DesignForge team-seats-year, where the copy failed half as often as live.
- **Small n.** 45 per arm detects only large effects. The 45-vs-100 choice was made from the 20-run live screen
  rate, which is itself noisy (CryptoVault 2/20 got 100 per arm).
- **Legible failures are mostly turn-cap and give-up runs**, not wrong picks. So a text fix only partly addresses
  them.
- **Grader.** The hedge rule (offering a second checkout link counts as a failure) decides the CryptoVault result.
- **Fix wording.** The fixes were written once, by claude-opus-5-5. The writer prompt was tightened after the first
  Codex review: neutral controls, family-word guard, and Whop-field limits. The two DesignForge fixes predate the
  family-word guard, but both pass the current checks.
- **Shoppers ran locally.** `claude -p` ran on the Mac, with browsers on Modal. Any future runs must put `claude -p`
  inside a Modal container. That is not built yet.
- **DeskTangle** quantity can only be set by clicking add repeatedly; there is no quantity field the shopper can
  type into, because the shopper tools cannot type.

### Review

Codex reviewed the code adversarially twice.
- **Fixed:** every finding except one. This covered errors being graded as successes, stale runs inheriting a new
  fix, plural units, duplicate labels, control neutrality, and api.ship ignoring its fix argument.
- **Not fixed:** the bundle-regex brittleness in the DeskTangle catalog. It fails loudly, only one store uses it, and
  it is documented here.
- **Could not refute:** insertion-only price edits, the prompt guard, the Whop write guard, variant separation, and
  exact cart comparison.

Codex also reviewed the results against the raw rows. It could not refute three things:
- the DesignForge seats-8mo acceptance (45 per arm, interleaved, all rows bound to one fix SHA, Fisher p = 0.0056);
- the claim that every CryptoVault fix-arm failure was a hedge on the correct plan;
- that the infrastructure exclusion was applied the same way in every arm.

Its one finding, an overstated count of zero-step runs, is corrected above.
