# POLLY, LOOK HERE: the live UI in one place

Everything behind https://legibleperi.netlify.app is in **[`site/`](site/)**, in TypeScript.

| File | What it is |
|------|------------|
| [`site/index.html`](site/index.html) | The page's markup and CSS. |
| [`site/src/app.ts`](site/src/app.ts) | **The page's code**: the brain/report view, the "Scan this store" box, the scanning screen and the before/after sliders. Edit this to change how the UI behaves. |
| [`site/src/build.ts`](site/src/build.ts) | Builds the site folder: the page, `app.ts` compiled to `app.js`, and the report data from `web/public/data/`. |
| [`site/src/api.ts`](site/src/api.ts) | The scan API the page calls (`POST /api/scan`, `GET /api/scan/<id>`): the guards (Whop stores only, one scan at a time, 10 scans and about $5 a day, off switch) and the calls to Modal. |
| [`site/src/scan.ts`](site/src/scan.ts) | The scan API's rules: which addresses may be scanned, scan stages, the result the page gets, the day's spend. |
| [`site/src/image.ts`](site/src/image.ts) | Turns a scan's page images into small JPEGs. |
| [`site/test/`](site/test/) | Tests for all of the above. |

Two files have to live outside `site/` because Netlify looks for them in fixed places:
[`mcp/netlify.toml`](mcp/netlify.toml) (build settings) and [`mcp/netlify/functions/scan.ts`](mcp/netlify/functions/scan.ts) (a one-line pointer to `site/src/api.ts`).

What stays in Python: the scan itself (`human/modal_scan.py`, the gaze and brain models on Modal GPUs) and the report data (`web/build_data.py`). `web/` is a separate React app (Krish's version), not the live page.

## Run it

```sh
npm install
npm run build -w @legible/site           # writes mcp/site/
python3 -m http.server -d mcp/site 8000   # open http://localhost:8000 (the scan button needs the API: use `npx netlify-cli dev` from mcp/)
npm test -w @legible/site
```

## Deploy

The live site is deployed by hand, not from GitHub pushes:

```sh
cd mcp && npx netlify-cli deploy --prod
```

The scan API needs `MODAL_TOKEN_ID` and `MODAL_TOKEN_SECRET` set on the Netlify site.
Turn scans off without a redeploy: `npx netlify-cli blobs:set legible-try off true` (`blobs:delete legible-try off` turns them back on).

**Push your change to `main` before deploying,** or the team won't have the code that's live.

## Local demo (the judges' run)

The front page can hand Scan and its Demo tab to the loop dashboard on the presenting laptop:

```sh
(cd viz && npm ci && npm run dev -- --port 3000)        # the dashboard
.venv/bin/python -m loop.server --port 8790              # the loop server (8765 is often taken)
node site/src/build.ts -o mcp/site --scan-api /api --viz-url "http://localhost:3000/?ws=ws://localhost:8790/ws&url="
python3 -m http.server -d mcp/site 8502                  # open http://localhost:8502
```

To put that page on Netlify, build as above (plus `node site/src/agent-replay/build.ts -o mcp/site` and the `/app/` build from
`mcp/netlify.toml`), then deploy with **`--no-build`**, or the CLI rebuilds from `netlify.toml` and drops `--viz-url`:
`npx netlify-cli deploy --prod --no-build --filter @legible/mcp --dir mcp/site`. Scan and Demo then work only on the laptop
running the dashboard and loop server. Each Scan starts a real loop run on Modal.

## Demo tab on the live site

The live site hosts a static copy of the loop dashboard at `/loop/` so the Demo tab works for anyone (the replay is recorded; there is no loop server there). Its end card's **Accept on DesignForge** (Accept changes / Undo / Versions) is live: it calls this site's own `/api/site/*` function (`mcp/src/site-demo.ts`), which holds DesignForge's owner key and can only promote two builds, the accepted-fix draft and the build that was live before. Netlify's own build does not make `/loop/`, so build and deploy from a laptop:

```
(cd viz && LEGIBLE_VIZ_BASE=/loop NEXT_PUBLIC_SITE_URL=/ NEXT_PUBLIC_OWNER_API=/api/site NEXT_PUBLIC_DEMO_RUN=designforge-demo npx next build)
LEGIBLE_SCAN_API=/api LEGIBLE_DEMO_URL=/loop/ npm run build -w @legible/site
node site/src/agent-replay/build.ts -o mcp/site
npm --prefix web run build -- --base=/app/ --outDir=../mcp/site/app --emptyOutDir
cp -R viz/out mcp/site/loop
npx netlify-cli deploy --prod --no-build --filter @legible/mcp --dir mcp/site
```

**One line does all of it** (draft, env vars, `/loop/` build, deploy), with the store owner's key in your shell:
`WHOP_API_KEY=… scripts/site-demo-setup.sh designforge`. Fallback on our own test store: `scripts/site-demo-setup.sh ours`.
Add `--no-deploy` to only print what it would set, `--reuse` to keep the last draft, `--passcode P` to require one.

What it sets (Functions scope), by hand if you must:

- `SITE_DEMO_WHOP_API_KEY`: DesignForge's owner key (`developer:manage_builds`). Never in the repo.
- `SITE_DEMO_APP_ID`: DesignForge's website app id (`app_...`).
- `SITE_DEMO_DRAFT_BUILD` and `SITE_DEMO_ORIGINAL_BUILD`: run `.venv/bin/python -m loop.site_demo --store designforge` once with DesignForge's key in `.env.local`. It prints `draft: apbu_...  live: apbu_...`: draft is DRAFT_BUILD, live is ORIGINAL_BUILD.
- `SITE_DEMO_URL=https://designforge-pro.whop.site/`
- `SITE_DEMO_FIX_TEXT=Includes 3 team seats.` (the text that proves the fix is live).
- Optional: `SITE_DEMO_PASSCODE` (writes then need it; the card asks once), `SITE_DEMO_FIX_FIND` (the Before line; defaults to DesignForge's).
- Kill switch: `SITE_DEMO_OFF=1`, then redeploy. Limits: 10 changes per IP per hour, 60 a day in total.
