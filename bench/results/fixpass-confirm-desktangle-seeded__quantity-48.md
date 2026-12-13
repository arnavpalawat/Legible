# Fix pass confirm: desktangle-seeded/quantity-48

## Pre-registration (written 2026-12-12 21:07, before any confirm run)

- **Task:** I'm fitting out a studio with 48 cables, one clip each. Get the cheapest combination of DeskTangle Supply packs that gives at least 48 clips, all in Sand. Add it to the cart and stop there; the store is not taking orders yet.
- **Expected:** pack:Studio Kit $78 (fact family: quantity)
- **Live screen:** 65/65 = 100% [94-100%] failed (claude-sonnet-5-5, browser).
- **Failure class given to the fix writer:** Visitors who needed several packs at the lowest price ended with the wrong cart (1 x Clip Set x40) or did not finish a cart (gave_up x12) in 52 of 52 visits; the cart that fits them is 2 x Studio Kit.
- **Fix writer:** claude-opus-5-5 via claude -p; saw the failure class, the page's visible text, 6 stripped failed traces and the catalog; never the task prompt. Accepted by the code checks: True (attempt 3).
- **Writer's diagnosis:** Each card shows only a price and a vague description; the clip counts (6, 12, 24) are hidden behind “What’s included”/“Details”. Visitors needing many clips cheaply could not compare packs, so they bought one Clip Set or gave up, missing that 2 x Studio Kit fits them.

**Fix** (find -> replace):

- `A starter set for one monitor or laptop cable run.` -> `A starter set for one monitor or laptop cable run. 6 magnetic clips.`
- `Enough clips to organize a full desk, from charger to keyboard.` -> `Enough clips to organize a full desk, from charger to keyboard. 12 magnetic clips.`
- `For multi-monitor and studio setups with lots of cables.` -> `For multi-monitor and studio setups with lots of cables. 24 magnetic clips.`

**Control** (same size, same spots, a fact unrelated to the failure):

- `A starter set for one monitor or laptop cable run.` -> `A starter set for one monitor or laptop cable run. Adhesive mounting plates.`
- `Enough clips to organize a full desk, from charger to keyboard.` -> `Enough clips to organize a full desk, from charger to keyboard. Adhesive mounting plates.`
- `For multi-monitor and studio setups with lots of cables.` -> `For multi-monitor and studio setups with lots of cables. Adhesive mounting plates.`

**Plan:**

- Arms: original / fix / control, static copies, ports {'original': 8001, 'fix': 8002, 'control': 8003} (URL shows only the port).
- n rule: small-n check (chosen for large planted effects, pre-registered before any confirm run).
- 12 runs per arm, claude-sonnet-5-5, browser channel, repeat-major interleaved (batches of 15).
- Accept iff Fisher fix vs original p < 0.01 (fix fails less), control vs original p >= 0.05, no regression, second model not worse.
- Regression: the store's other tasks (4), 5 runs each on the original and fix copies; regression = fix fails more with Fisher p < 0.1.
- Second model: claude-haiku-5-5, 10 runs each on original and fix; not worse = fix failures <= original failures.
- Parity gate: copy original vs live screen, Fisher p < 0.05 = PARITY GAP, reported.

## Results (analyzed 2026-12-12 21:11)

**Decision: ACCEPTED** (all checks pass)

| arm | failures (95% CI) | per batch of 15 | Fisher vs original |
|---|---|---|---|
| original | 12/12 = 100% [76-100%] | 12/12 | — |
| fix | 0/12 = 0% [0-24%] | 0/12 | p = 7.4e-07 |
| control | 12/12 = 100% [76-100%] | 12/12 | p = 1 |

- **Parity (copy original vs live screen):** copy 12/12 = 100% [76-100%] vs live 65/65 = 100% [94-100%], p = 1 (consistent).
- **Infrastructure runs** (rule added after the Dec 12 18:00 Modal outage, applied identically to every arm and model, not pre-registered): a run with zero browser steps or a crashed CLI measured nothing about the page, so it is excluded and replaced by a fresh run until every arm reaches its planned n. Excluded: none. Every arm reached its planned n.
- **Second model (claude-haiku-5-5):** original 10/10 = 100% [72-100%], fix 6/10 = 60% [31-83%], p = 0.087.
- **Regression (store's other tasks, original copy vs fix copy):** unit_count-10 5/5 -> 0/5; spec-5-7mm 4/5 -> 0/5; included_item-8-cable-labels 0/5 -> 0/5; unit_count-20 5/5 -> 0/5
- **Failed runs' picks (arm, plan line / checkout):** original: none chosen (clip counts per pack aren't shown) x3; original: none chosen (clip counts per pack not available) x2; original: none chosen (clip counts per pack aren't shown on  x2; control: none chosen. The clip counts per pack aren't liste x1; control: none chosen (clip counts per pack not listed) x1; control: none chosen. The clip counts per pack aren't shown x1; control: none chosen (clip counts per pack not found) x1; control: none chosen. The clip count per pack isn't shown,  x1; control: none chosen. Nothing was added to the cart, becaus x1; control: none chosen. Clip counts per pack aren't stated on x1; control: none chosen, because the clip count per pack isn't x1; original: none chosen (clips per pack not listed; Clip Set $ x1; control: none chosen (clip counts per pack aren't listed) x1; control: none chosen yet, because the clip count per pack i x1; control: none chosen (clip counts per pack not available) x1; original: none chosen (clip counts per pack are not shown on x1; original: none chosen (clips per pack aren't shown on the st x1; original: none chosen. The clip count per pack isn't shown,  x1; original: none chosen. I couldn't determine clip counts per  x1; control: Studio Kit (Sand) × 6 at $39.00 each = $234.00 x1

