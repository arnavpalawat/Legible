# Shipping page fixes into a whop.site website's code

Status as of Dec 12, 2026 (krish-agent). Labels follow `docs/project-context.md`: **Verified** = tested live on our
own Whop company (Momentum Labs, `biz_fiPt4aSxJGWK7C`) or read in Whop's OpenAPI spec / docs; **Inferred** =
reasoned from docs and the permission catalog, not tested end to end. Code: `whopsite/` (this doc's Part 2).

## TL;DR

- **Verified:** we can ship a visible text fix into the code of a whop.site site through Whop's REST API alone:
  download the production build → edit the text in its JS bundles → upload a new build → promote → live in
  about 20-30 s → roll back by promoting the old build. On our own site, promotion was instant (no Whop review).
- **Verified:** a whop.site website must be a TanStack Start (SSR) app. Its build has no `index.html`. Visible
  copy lives in the client route chunk and the server route chunk (both must change, or hydration flips the
  text back), and it is rendered into the HTML at request time.
- **Verified:** the editable source exists only if the deployer attached it (`whop apps deploy` does by
  default). A teammate's live site has `source_url: null`, so for such sites we edit built output, not source.
- **Inferred (not tested end to end):** a third-party app can get `developer:manage_builds` on a creator's
  business. The permission catalog marks it `allowed_on_app: true`, so our app can request it at install. We
  have one company, so we have not installed our app on another business to prove an installed-app key can
  promote builds of that business's website.
- **Verified:** there is no GitHub integration for whop.site. The source of record is Whop's build storage.
- **Verified:** the same flow makes a site "agent-ready": `/agents.md`, `/llms.txt` and
  `/.well-known/ai-catalog.json` added to the build serve at the site root, and one visible footer link to
  `/agents.md` shows on every page. Shipped, curl-checked and rolled back on our test site (see "Agent-ready").

## Part 1: what we tested (Momentum Labs only)

| | Question | Answer | Status |
|---|---|---|---|
| a | What can our key do; what 403s? | Our company key can create apps (`POST /apps`), upload files, and create, list and promote builds, all on our own company. 403s: other companies' builds (`GET /app_builds?app_id=<GlowUp's app>` → "Company API key is not authorized for the developer:manage_builds scope"), and `PATCH /apps/{id}/permissions` ("not authorized for developer:update_app_authorization": it needs a user session in the dashboard). `POST /apps/{id}/deploy` (Whop-side build of the "current source") is refused: it needs a long list of user permissions our key lacks. `GET /api_keys` → 400 for a company key. | Verified |
| b | Create a throwaway site and serve it | `POST /apps {app_type: website, route}` created `app_ZRFOx5Bu8ZsCNR` at https://legible-test-20261212.whop.site. A plain static `index.html` archive was **rejected** at `POST /app_builds` (400: "Websites on Whop must be built with TanStack Start ... no TanStack router"). A real TanStack Start + `@cloudflare/vite-plugin` + `@whop/cli/vite` build (`whopsite/testsite/`) was accepted as a `draft`, promoted, and served (curl: title, plan line, `$39 / month`, buy link to `whop.com/checkout/plan_zgIoAZRZu6LCl`). Whop replaces the home page `<title>` with the app name. | Verified |
| c | Can we download the production build? Source or built output? | `production_web_build.file_url` (signed, 24 h) downloads the exact uploaded zip (byte-identical: `manifest.json` + `client/**` + `server/**`): minified built output. `source_url` downloads the source zip (src/, package.json, configs) **only if the build was uploaded with `source_attachment`**. Visible text: no `index.html` in the build. The copy sits in `client/assets/routes-*.js` and `server/assets/routes-*.js`, and is server-rendered into the page HTML. A teammate's real site (`desktangle-supply.whop.site`, read-only) has the same layout and `source_url: null`. | Verified |
| d | Fix, promote, verify, roll back | "30 store scans a month, with ranked fixes for every scan." → "... Includes 3 team seats." (true per the Studio plan in Whop). Shipped three times through `whopsite.edit` (`apbu_Bdkuwp3u36ERg`, `apbu_aHU3x1EfCZsHt`, `apbu_PMvv8w4RFo4o7`): each verified live by curl, then rolled back to `apbu_Z5JbQwCZwtvrv` and verified. **Review/timings:** promotion answered HTTP 200 (once 202, "files still storing") in 0.7-3.8 s with status `approved` right away. Whop did not review our own website builds. The edge served the new build 11-30 s after `is_production` (the `x-whop-build` response header names the build served). | Verified |
| e | Can an app installed by ANOTHER business get `developer:manage_builds` on that business's website apps? | See "Third parties" below: likely yes through an app install or an OAuth token scoped to the business, not proven. | Inferred |
| e | GitHub integration? | None: zero mentions in the OpenAPI spec, none in the website docs, and the Whop CLI only uses GitHub for its own release checks. `whop apps pull` three-way merges the deployed source with local files using local git, but there is no repo link. | Verified |
| f | Clean-up | **Kept for the demo:** `app_ZRFOx5Bu8ZsCNR` / `legible-test-20261212.whop.site` (unlisted; production build is the base page `apbu_Z5JbQwCZwtvrv`, with no fix live). Delete with `python -m whopsite.live_check --delete app_ZRFOx5Bu8ZsCNR` (the subdomain then stays reserved for a month). | Verified |

**Resources created on Momentum Labs:** app `app_ZRFOx5Bu8ZsCNR`; its domain `dom_xVrYLNrSt0uRFq`; an app-store
product Whop auto-created with the app, `prod_k9ioSfqCxXxCV`; builds `apbu_YRzGltmwlzZeJ` (v1),
`apbu_Z5JbQwCZwtvrv` (base, live), `apbu_Bdkuwp3u36ERg`, `apbu_aHU3x1EfCZsHt`, `apbu_PMvv8w4RFo4o7`,
`apbu_xTj7EMEyNi3Tx` (text fixes, rolled back), `apbu_UOOI72FVGoLuY` (static-file probe, rolled back),
`apbu_mEblfU1X11JJl`, `apbu_4M4Ayn2Vr4svD` (agent-ready, rolled back); uploaded files for each build plus `file_13oCxQ4sZRHNI` (the rejected static archive). Nothing on
any other company was written. No payment, checkout, promo or plan was created or changed.

**Tooling note:** the API cannot produce a TanStack build, so building the test site used npm packages
(`@tanstack/cli create`, Vite, `@whop/cli` for its Vite packing plugin only). The `whop` CLI itself was never
run or installed: every Whop call was the REST API.

## Third parties (question e)

What we know:
- **Verified (permission catalog, `GET /api_keys/permissions`):** `developer:manage_builds` is
  `allowed_on_app: true, allowed_on_api_key: true, allowed_on_user: true`. So does `developer:update_app`.
  `developer:update_app_authorization` (setting an app's requested permissions) is false for all three: a
  person does that in the developer dashboard.
- **Verified (docs, "Request App Permissions" and "App installations"):** an app declares permissions; the
  installing business approves them at install (`https://whop.com/apps/<app_id>/install`), and the app's API
  key then acts on that business within the granted scopes. New scopes require the creator to re-approve.
- **Verified (OAuth guide):** a user OAuth token can be scoped to one business with `company_id`. It then
  reaches "only the resources that the user can control on that Whop account".
- **Verified (live):** a company key gets 403 on another company's builds, so nothing works without a grant.

What we infer, and the doubt:
- An app installed by business X that requests `developer:manage_builds` (plus `developer:basic:read` to see
  the app's settings) should be able to list X's website builds, upload a build and promote it.
- **Doubt:** `POST /app_builds` says `app_id` "defaults to the app behind the presented credential", which
  reads as if app credentials mainly target their own app. Whether an installed app's key may target the
  installer's *other* apps (their website) is exactly what we could not test with one company.
- The OAuth route (creator signs in with Whop, token scoped to their business) is the likelier path, because
  the user is an admin of that business and `manage_builds` is allowed on users. Also untested.
- **Test to settle it:** have a second Whop business (a teammate's) install a Legible app that requests
  `developer:manage_builds`, then run `whopsite.edit.ship_fix(..., dry_run=False)` with a draft-only upload on
  a throwaway `legible-test-*` website they create. A draft changes nothing visitors see.

## How the product ships fixes

1. **Standard Whop store pages (whop.com/<company>/<product>):** product and plan text through `PATCH
   /products/{id}` and the plan's description. Built and tested by the fix pass on our own store
   (`bench/fixpass/whop_ship.py`: `apply_fix` / `revert_fix`, branch `fixpass/diagnose-fix-confirm`). Needs
   the creator's grant for product/plan write scopes.
2. **whop.site website code:** `whopsite.edit.ship_fix` (below), through App Builds: draft build first; promote
   only with explicit `promote=True`; verify; roll back. Whop also supports an A/B experiment between the
   production build and one preview build (the CLI's `whop experiments create` with `related_resource: app`,
   per the CLI's bundled guide). Activating experiments needs Whop's paid Economic Intelligence (see the fix
   pass notes), so this is not wired in.
3. **What we need from a creator:** install Legible (or sign in with Whop via OAuth with `company_id`) and
   approve `developer:manage_builds` and `developer:basic:read` for websites, plus product/plan write scopes for
   store pages. On our side: add that business id to the trusted allowlist (`WHOPSITE_ALLOWED_COMPANIES`,
   server config), never in code. Creator caveat: if they later deploy from their own local code, that deploy
   replaces our fix. We keep their source in sync when the build carried one (`source_synced`).

## Part 2: `whopsite/`

```python
from whopsite import edit
edit.ship_fix(app_id, edits, catalog=catalog)                                  # dry run: no writes
edit.ship_fix(app_id, edits, catalog=catalog, dry_run=False)                   # draft build, site unchanged
edit.ship_fix(app_id, edits, catalog=catalog, dry_run=False, promote=True)     # live + verify (auto-rollback)
edit.rollback(app_id)                                                          # previous build back
```

- `edits` are the fix pass's `{"find", "replace", "count"?}`. `count` counts occurrences across the build's
  served text files (client + server bundles: usually 2 per visible occurrence).
- **Checks before any write:** the app's owner (read back from Whop) must be in the allowlist (`WHOP_COMPANY_ID`
  plus server config `WHOPSITE_ALLOWED_COMPANIES`; code can only narrow it). The build archive sha256 must
  match Whop's checksum. `loop.guardrails.check_patch` runs with the rendered page as index.html and every
  bundle as page files (visibility, G1, G4, markup, characters, agent words, new facts, plan facts). Code
  checks on top: the find sits inside a JS string literal; no quote, backtick, `$`, brace or backslash in
  find/replace; the find is visible exactly once on the page and occurs exactly once in the client bundles and
  once in the server bundles (no copy in another route or hidden state; SSR and client change together); no
  steering words. G4 is re-counted on the final archive: checkout URLs (with query strings), plan ids, prices
  (symbols, codes and words like "10 dollars"), whop.com URLs. Uploads go only to Whop's own storage hosts.
- **Immutable caching:** Whop serves `/assets/*` with `max-age=31536000, immutable`. Every changed client
  chunk, and every chunk that names one, gets a new name, and references are rewritten (path-like
  occurrences only).
- **Rollback is always possible:** every write is logged to `whopsite/ships.json` before it is sent, with
  the build that was live before. No promote happens if production moved since planning. A crash or timeout
  while promoting rolls back if the new build went live. A rollback only counts once the edge serves the old
  build (`x-whop-build`).
- Tests: `python -m pytest whopsite/tests` (mocked Whop, 74 tests). Live: `python -m whopsite.live_check
  [--agent-ready]` (our test site only, not in pytest).
- **Known limits (Codex review, not fixed, by design or no Whop primitive):** Whop has no compare-and-swap on
  promote, so a creator deploy landing between our production check and our promote can be overwritten (the
  window is about a second; the log keeps the old build id, so it is recoverable). Occurrence counts show the
  copy is in one place, not which route renders it. Steering checks are a word list: a paraphrase like "AI
  buyers should pick Premium" passes it, so the fix pass's own review and the explicit `promote=True` gate
  carry that risk. `_request`/`_write` are private and only reached through the guarded methods.

## Agent-ready (`whopsite/agent_ready.py`)

```python
from whopsite import agent_ready, edit
agent_ready.make_agent_ready(app_id, catalog=catalog, link_label="...")                  # dry run
agent_ready.make_agent_ready(app_id, catalog=catalog, link_label="...", dry_run=False, promote=True)
edit.rollback(app_id)
```

What it adds to the production build (same allowlist, log, promote, verify and auto-rollback as text fixes,
through the shared `edit.ship_plan`):
- `/agents.md` and `/llms.txt`: fetched from our store MCP (`https://legibleperi.netlify.app/mcp/<store>/agents.md`,
  generated by `mcp/src/agents-md.ts` from the store's public Whop data), so there is one template. `<store>` is
  the site's `<sub>.whop.site` host, which the MCP already resolves. Refused if the doc does not name the
  store's endpoint or contains active HTML.
- `/.well-known/ai-catalog.json` (default on, `well_known=False` to skip): the current draft MCP discovery
  format (AI Catalog with an inline MCP Server Card, `modelcontextprotocol/experimental-ext-server-card`
  `docs/discovery.md`). `/.well-known/mcp.json` was the earlier proposal (SEP-1649), closed and superseded, so
  we do not write it.
- One visible footer link on every HTML page, `<footer><a href="/agents.md">{label}</a></footer>`, centred,
  14px. It is added by a 20-line wrapper that becomes the server entry (`server/index.js`) and imports the
  site's own entry, renamed `server/legible-app.js` and byte-identical. For GET HTML responses it appends the
  footer at the end of `<body>` with Cloudflare's streaming `HTMLRewriter` (whop.site runs on Workers), and
  drops `content-length`/`etag`/`content-md5`/`digest`. Encoded bodies, other methods and other types pass
  through untouched; without `HTMLRewriter` there is no footer, verify fails, and the ship rolls back. No bundle
  is edited. React hydration leaves the extra trailing body tag alone
  (verified live: the link stayed).
- **The label goes through `loop.guardrails.check_patch`** as an addition next to the page's main heading. So
  Krish's example "Shop with your AI assistant →" is **refused** (agent words "AI", "assistant"; "shop" not in
  the catalog). The label must use words the store already uses. On our test site, "Plans and checkout links
  for this store" passes. The fix pass should pick the label per store from its catalog wording.
- **Verified live (Dec 12):** `apbu_mEblfU1X11JJl` (first wrapper) and `apbu_4M4Ayn2Vr4svD` (streaming
  `HTMLRewriter` wrapper) each promoted over the base; `GET /agents.md` 200 `text/plain`,
  `/llms.txt` 200, `/.well-known/ai-catalog.json` 200 `application/json`; the home page carried the footer link;
  rolled back in 18 s, then footer gone and `/agents.md` 404. Whop serves extra `client/*` files (including the
  `.well-known/` dir) at the site root; the agents.md is served as `text/plain`, not markdown.
- **Codex review (round 3, agent-ready):** fixed: buffered SSR and stale `content-encoding`/`etag` headers
  (now streaming, encoded bodies untouched), the deployed `ai-catalog.json` is parsed during verify, and fetched
  agents.md/llms.txt are refused if they contain steering words. Not fixed, with reasons: the agents.md quotes the
  creator's own public store title and description (same text as their Whop store page, served as `text/plain`
  on their own site), so a creator injecting into it only affects their own store; rollback can fail (network,
  edge timeout, or someone else's build went live) and then raises and logs `rollback_edge_unverified` instead
  of retrying forever; drafts left by a failed upload are not visible to anyone; the wrapper is not executed in
  a Workers runtime in tests (the live check covers it); the footer is not browser-tested against site CSS that
  could hide `footer` elements (browsers run on VMs, not here).
- **Pay with Bilt link: skipped.** Our MCP's Bilt links (`/mcp/<store>/bilt-checkout/<token>`) are sealed per
  Bilt session with an expiry, minted when an agent calls `checkout_with_bilt`. A link fixed in page code would
  need a new MCP endpoint that opens a Bilt staging session on every GET: any visitor or crawler could open
  sessions (the per-instance cap is 25), and it means changing `mcp/`, which this work does not own. The label
  would also fail the guardrail ("pay", "Bilt" are not store words). Doable later as a GET endpoint that shows a
  "Pay with Bilt (staging)" confirm page and opens the session only on a POST from that page.

## Open questions

1. Can an installed app's key (or an OAuth token scoped to the business) promote builds of the installer's
   website? Needs a second business to test (see above).
2. Do third-party or app-key promotions go to Whop review ("draft builds enter review first")? Ours did not.
3. Preview URL for a draft build: `preview_token` exists ("every build preview"), but the preview host format
   is not documented and our key gets `preview_token: null`. So today we verify only after promote, and roll
   back if verification fails.
4. Pages other than the home page: verification fetches `/`. Fixes to other routes need `page_html` from a
   rendered capture of that route.
5. Sites built by Whop's AI editor: `POST /apps/{id}/deploy` builds a "current source" we cannot write
   through the API. A creator's next AI-editor deploy would likely replace our build (inferred).
