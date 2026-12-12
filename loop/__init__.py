"""The optimization loop shell (docs/rl-loop.md, as revised in "Revision after adversarial review").

The loop does not evaluate agents itself. The fix pass (`bench/fixpass/`) does task generation, the screen,
fix writing, the confirm round and shipping; `loop.engine` is the only door to it. This package adds the
orchestration around those steps: candidate selection from the screen, extra edit guardrails (G1-G6), an LLM
critic that reads the edited page as a person would, a human-side guardrail from real models only, the accept
rule on the confirm result, edit history with rollback, a trajectory.json checkpoint and a usage budget.

    python -m loop --url https://designforge-pro.whop.site/ --max-rounds 3 --budget-usd 20 --out loop_out/df
    python -m loop --url https://example.whop.site/ --dry-run --out /tmp/loop-dry   # fakes end to end
"""
