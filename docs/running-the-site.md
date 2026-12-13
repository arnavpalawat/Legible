# Running the Legible site locally

The main site (brain visualization, scan flow, typing animation) lives in `site/` and gets built to `mcp/site/`.

## Prerequisites

- Node.js >= 23.6

## Build

```bash
cd site
npm install
npm run build
```

This compiles `site/src/app.ts` + `site/index.html` into `mcp/site/` (the output directory).

## Serve

```bash
python3 -m http.server -d mcp/site 8000
```

Open **http://localhost:8000**.

## What it runs

- 10,086-point WebGL brain visualization colored by TRIBE v2 fMRI region activity
- Store URL input with typewriter animation cycling through Whop URLs
- Scan flow: paste a URL, click Scan, in-page transition to scanning view
- Deployed to https://legibleperi.netlify.app via Netlify
