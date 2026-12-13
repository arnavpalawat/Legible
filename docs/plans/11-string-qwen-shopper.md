# Plan 11: String + Qwen Shopper Agent

## Goal
Replace the `claude -p` shopper system with String Web Access API (browser) + Qwen 2.5-32B (reasoning on Modal H100).

## Architecture

```
Shopper Agent Loop (new module: bench/string_shopper.py)
  1. String /v1/fetch → page markdown + DOM
  2. Qwen (Modal H100) reads page, decides actions
  3. String /v1/fetch with actions[] → executes click/type/scroll → new page state
  4. Repeat until Qwen says "checkout reached" or max turns
  5. Return AgentRun-compatible result
```

## Drop-in Interface

The existing `runner.run_grid()` accepts an injected `runner=` parameter. Our new runner must match:

```python
def string_qwen_runner(
    system_prompt: str,
    task_prompt: str,
    mcp_config: dict | str,     # ignored — we use String, not MCP
    allowed_tools: list[str],   # ignored
    model: str = "Qwen/Qwen2.5-32B-Instruct",
    max_turns: int = 20,
    timeout: float = 300.0,
    transcript_path: Path | str | None = None,
    **kwargs,
) -> harness.AgentRun
```

Returns: `harness.AgentRun` with `.steps`, `.final_text`, `.usage`, `.seconds`, `.error`, `.results`, `.result_errors`

## String API Details

**Endpoint:** `POST https://request.usestring.ai/v1/fetch`
**Auth:** `Authorization: Bearer $STRING_API_KEY`
**Actions format:**
```json
{
  "url": "https://store.whop.site/",
  "actions": [
    {"type": "click", "selector": ".plan-card"},
    {"type": "wait", "selector": ".checkout"},
    {"type": "screenshot"}
  ],
  "format": "markdown"
}
```

Actions execute sequentially in same browser session. State persists. Up to 50 actions per request.

## Qwen Decision Prompt

Each turn, Qwen sees:
- System: SHOPPER_RULES (from bench/harness.py) + "Return JSON with actions[]"
- User: current page markdown + task prompt + history of previous actions

Qwen returns structured JSON:
```json
{
  "reasoning": "The Pro plan matches the user's need for team seats",
  "actions": [
    {"type": "click", "selector": "text=Pro Plan"},
    {"type": "wait", "selector": ".checkout-button"}
  ],
  "done": false,
  "final_answer": null
}
```

When `done: true`, the agent stops and `final_answer` contains PLAN: and CHECKOUT: lines.

## Grading

Existing grading logic stays unchanged:
- `runner.grade_plan_title()` for plan-title tasks
- `runner.grade_cart()` + `runner.cart_from_results()` for cart tasks
- The `final_answer` from Qwen feeds directly into grading

## Files to Create/Modify

| File | Action |
|------|--------|
| `bench/string_shopper.py` | **NEW** — String API client + Qwen agent loop |
| `loop/qwen_critic.py` | Add `qwen_agent_decide()` function for the agent loop (reuse existing Modal H100 app) |
| `bench/fixpass/runner.py` | No changes — `runner=` injection already supported |
| `bench/fixpass/screen.py` | Minor: use `string_shopper.make_runner()` instead of `modal_shopper.make_runner()` |
| `bench/fixpass/confirm.py` | Minor: use `string_shopper.make_runner()` |
| `loop/server.py` | Use `string_shopper.make_runner()` |

## Key Design Decisions

1. **One String request per Qwen turn** — each turn is: fetch page → Qwen decides → execute actions. This keeps the loop simple.
2. **Qwen sees markdown, not raw HTML** — String returns cleaned markdown by default, which is what Qwen reasons about.
3. **Transcript compatibility** — write stream-json-compatible transcripts so existing analysis tools work.
4. **No MCP dependency** — String is a REST API, not MCP. The `mcp_config` parameter is ignored.
5. **Concurrency** — `MAX_PARALLEL` controls concurrent String requests. String's rate limits TBD.

## Budget Impact

- No Modal browser containers (saves ~$0.004/min per container)
- String API costs per request (from user's String balance)
- Qwen inference on Modal H100 (~$3.95/hr, shared with fix writer)
