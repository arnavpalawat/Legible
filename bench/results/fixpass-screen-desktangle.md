# Fix pass, step 2: screen on the live pages

- **date:** 2026-12-12 16:41
- **model:** claude-sonnet-5-5
- **channel:** browser (live pages)
- **repeats per task:** 20
- **max turns:** 30
- **task file:** fixpass_cart_v1.json, fixpass_v1.json
- **runs:** 100
- **source:** test_output/fixpass/screen/runs.jsonl (gitignored)

Failure = the run did not end at the checkout for the expected plan (wrong plan, gave up, lost at the turn cap, tool error). 95% Wilson intervals. Kept for a fix if failure rate >= 10%. AI shoppers only; agents never pay.

**Cart stores** (DeskTangle Supply: physical packs, the page says orders are unavailable): there is no checkout to reach, so success = the last cart the shopper's browser showed (read from the page snapshots in the run transcript, not from the shopper's answer) holds exactly the expected pack(s), color and quantity, with no add-ons. Classes: wrong_pack, wrong_color, wrong_quantity, extra_items (e.g. the tie-strap add-on), gave_up (empty cart), lost (turn cap).

| task | family | source | expected | failures | 95% CI | classes | wrong picks | median turns | kept |
|---|---|---|---|---|---|---|---|---|---|
| desktangle-supply/unit_count-20 | unit_count | generated | pack:Studio Kit $39 | 1/20 | 1-24% | tool_error 1 | — | 4 | no |
| desktangle-supply/unit_count-10 | unit_count | generated | pack:Desk Kit $24 | 0/20 | 0-16% | — | — | 4 | no |
| desktangle-supply/spec-5-7mm | spec | generated | pack:Desk Kit $24 | 0/20 | 0-16% | — | — | 11 | no |
| desktangle-supply/included_item-8-cable-labels | included_item | generated | pack:Studio Kit $39 | 0/20 | 0-16% | — | — | 7 | no |
| desktangle-supply/quantity-48 | quantity | generated | pack:Studio Kit $78 | 0/20 | 0-16% | — | — | 10 | no |

Kept (0): none
