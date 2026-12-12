# Test-store traps for WhopBench (for Polly)

Goal: realistic friction that real stores have, so AI shoppers make real mistakes we can explain and fix.

Rules:
- Everything must be **visible to human visitors**. No hidden text, no instructions aimed at AI agents, no text written to trick a model.
- One or two traps per store, so we know which trap caused which mistake.
- Keep each store's MCP products and plans matching the page (same names and prices). The bench checks both.

| Store | Trap to build in | What a shopper will be asked |
|---|---|---|
| glowup-fitness | **Identical buttons.** Four plan cards, each with the same "Buy Now" button. The plan name sits only in a heading above each card, and the card text is similar. | "Buy the cheapest program for a beginner." |
| codementor-elite | **Look-alike names.** Two plans with near-identical names ("Pro" vs "Pro Plus"), where the difference is one feature line further down the card. | "Get the plan that includes 1:1 code review." |
| cryptovault-signals | **Monthly vs annual.** A monthly/annual toggle. Annual shows the per-month price in big text, and the yearly total appears only in small print. | "Cheapest way to get Delta Edge for one month." |
| designforge-pro | **Misleading badge.** A "Most Popular" or "Best Value" badge on the expensive plan, while a cheaper plan already covers the need. The key feature is behind a "See all features" expander. | "Cheapest plan that supports team seats." |

Optional extras if there's time (still visible and realistic):
- An upsell or bundle card placed before the base plan.
- A "Starting at $X" price where X belongs to a different plan than the one shown.
- A sold-out or "coming soon" plan that still has a button.

When the pages are live, send Krish the URLs. The tasks, correct answers and shortest paths get rewritten from the new pages, then both channels rerun.
