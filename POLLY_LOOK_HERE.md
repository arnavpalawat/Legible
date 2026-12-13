# POLLY, LOOK HERE: the live UI in one place

The site at https://legibleperi.netlify.app comes from these files on `main`. Nothing else is needed.

| # | File | What it is |
|---|------|------------|
| 1 | [`ui/show.html`](ui/show.html) | **The whole page.** One file of HTML, CSS and JS: the brain/report view, the "Scan this store" box, the scanning page and the before/after sliders. Edit this one to change the UI. |
| 2 | [`ui/show.py`](ui/show.py) | Builds the site folder: copies `show.html` to `index.html`, plus the report data from `web/public/data/` (JSON and the before/after JPEGs). |
| 3 | [`human/modal_web.py`](human/modal_web.py) | The scan API the page calls (`POST /scan`, `GET /scan/<id>`). Runs on Modal. |
| 4 | [`mcp/netlify.toml`](mcp/netlify.toml) | Netlify settings: the build command and `LEGIBLE_SCAN_API`, the scan API address. |
| 5 | [`ui/tests/test_show.py`](ui/tests/test_show.py) | Tests for the builder. |

`web/` is a separate React app (Krish's version). It is **not** the live page.

## See it locally

```sh
git pull
python3 -m ui.show -o mcp/site --scan-api https://arnavprshah--legible-try-web.us-east.modal.run
python3 -m http.server -d mcp/site 8000   # open http://localhost:8000
```

Leave out `--scan-api` to hide the "Scan this store" button. `mcp/site/` is build output and gitignored, so don't look for it on GitHub.

## Deploy

The live site is deployed by hand, not from GitHub pushes:

```sh
cd mcp && npx netlify-cli deploy --prod
```

**Push your change to `main` before deploying,** or the team won't have the code that's live.

## Test

```sh
.venv/bin/python -m pytest -q ui/tests human/tests/test_modal_web.py
```
