# Agent scan result (agent side's twin of the human scan_result.json)

`bench/scan_result.py` writes one JSON per page. It holds every agent measurement as pure data: no diagnoses and no fixes. Those come from the shared suggestion layer (`docs/suggestions.md`).

Conventions are the same as `human/output/scan_result.py`:
- `bbox` is `{x, y, w, h}` in page CSS px, from a 1280px-wide capture. The agent's snapshots use the human capture code (`human.capture`) at the same width, so the boxes line up.
- `section_idx`.
- ISO timestamps.

```bash
python -m bench.scan_result --bench-dir test_output/bench/<run> --page https://glowup-fitness.whop.site/ \
  [--brain brain_result.json --brain-snapshot snapshot.json] [--human human_scan_result.json] --out agent_scan_result.json
```

| key | what's in it |
|---|---|
| `meta` | url, timestamp, models, channels, run counts, brain model, `side: "agent"`, the human scan's url if matched |
| `capture` | the page as the agent's browser saw it: sections, clickable elements, text blocks, screenshot, page size |
| `runs` | one record per benchmark run of a task that starts on this page (MCP runs included: they never open the page but are this store's benchmark), in the playbook's Stage 1b fields: success, failure_type, total_steps, total_tokens, total_wall_ms, total_cost_usd, shortest_known_path, efficiency, first_wrong_step, has_brain_analysis, plus the steps |
| `clicks` | every element agents clicked on this page: count, on successful vs failed runs, how often it was the first wrong click, and which runs. Identical buttons are told apart by the page the click led to. |
| `brain` | the agent-brain result for a decision on this page: choice, runner-up, valid mass, hesitation, shuffle gate, candidates, per-element effects with boxes, sections, hero. Open model (Qwen) only. |
| `scores` | `agent_score` per the playbook (§3, MCP channel, best model), scores per channel and model, and per section (clicks, first wrong clicks, brain effect in nats) |
| `match` | only with `--human`: the agent-section → human-section mapping, by box overlap |

**Matching up with the human scan.** With `--human`, every agent section, element, click and brain element gets `human_section_idx`, the smallest human section containing its center. The UI can then put agent data on the human's sections directly, with no second section scheme.
