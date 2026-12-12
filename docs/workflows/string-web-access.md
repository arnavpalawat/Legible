# String Web Access — Agent-Side Playbook

> **Scope**: How the Claude Code agent uses String Web Access MCP tools
> to power (A) competitive benchmarking and (D) full-store audits.

## Architecture

String MCP tools (`web_access_search`, `web_access_fetch`,
`web_access_sitemap_*`) are callable only from the agent layer.
Python modules consume the results via JSON files on disk.

```
Agent tier                           Python tier
─────────────                        ────────────
web_access_search / sitemap_*   →    scan_result.json (per URL)
                                     ↓
                                     competitive_landscape.py
                                     store_audit.py
                                     ↓
                                     landscape_report.json / audit_report.json
```

The bridge is the filesystem: the agent runs `generate_report()` for
each URL (which writes `scan_result.json`), then calls the Python
aggregation modules to produce final reports.

---

## Feature A — Competitive Benchmarking

### Protocol

1. **Obtain target store info.**
   The target store should already have a `scan_result.json` from a
   prior pipeline run, or the agent runs `generate_report(target_url)`.

2. **Search for competitors.**
   ```
   web_access_search("whop store {category} site:whop.com")
   ```
   Extract URLs from search results.

3. **Filter results.**
   - Keep only `*.whop.com` / `*.whop.site` URLs.
   - Exclude the target URL itself.
   - Cap at 5 competitors (to stay within reasonable cost/time).

4. **Run the pipeline on each competitor.**
   For each competitor URL:
   ```python
   from human.visualization.report import generate_report
   generate_report(url=comp_url, output_dir=f"output/{comp_slug}")
   ```
   This writes `output/{comp_slug}/scan_result.json`.

5. **Build the landscape report.**
   ```python
   from human.competitive_landscape import (
       load_competitor_scans,
       build_landscape_report,
   )
   import json
   from pathlib import Path

   target_sr = json.loads(Path("output/target/scan_result.json").read_text())
   comp_dirs = [Path(f"output/{slug}") for slug in competitor_slugs]
   competitors = load_competitor_scans(comp_dirs)
   report = build_landscape_report(target_sr, competitors)

   Path("output/target/landscape_report.json").write_text(
       json.dumps(report, indent=2)
   )
   ```

6. **Optionally embed in scan_result.**
   Pass `landscape=report` to `build_scan_result()` to include the
   landscape data in the target's unified result.

### Output Schema

See `build_landscape_report()` in `human/competitive_landscape.py`.
Top-level keys: `target`, `competitors`, `comparison`, `findings`.

---

## Feature D — Full-Store Audit

### Protocol

1. **Check sitemap crawl cost.**
   ```
   web_access_sitemap_quote(url=store_url)
   ```
   Review the estimated page count and credit cost. Confirm with user
   before proceeding if cost is high.

2. **Start the crawl.**
   ```
   web_access_sitemap_start(url=store_url)
   ```
   Returns a crawl ID.

3. **Poll until complete.**
   ```
   web_access_sitemap_status(crawl_id=crawl_id)
   ```
   Repeat until status is `"complete"`.

4. **Retrieve discovered URLs.**
   ```
   web_access_sitemap_page(crawl_id=crawl_id, page=1)
   ```
   Paginate to collect all URLs.

5. **Filter to content pages.**
   Exclude:
   - Asset URLs (`.js`, `.css`, `.png`, `.jpg`, `.svg`, `.woff`)
   - API endpoints (`/api/`, `/graphql`)
   - Admin/auth pages (`/login`, `/admin`, `/settings`)
   - Duplicate parameterized URLs (keep one per path)

6. **Run the pipeline on each page.**
   For each content URL:
   ```python
   from human.visualization.report import generate_report
   slug = urlparse(url).path.strip("/").replace("/", "_") or "home"
   generate_report(url=url, output_dir=f"output/audit/{slug}")
   ```

7. **Build the audit report.**
   ```python
   from human.store_audit import load_page_scans, build_audit_report
   import json
   from pathlib import Path

   pages = load_page_scans(Path("output/audit"))
   report = build_audit_report(pages, store_url, store_name="My Store")

   Path("output/audit/audit_report.json").write_text(
       json.dumps(report, indent=2)
   )
   ```

### Output Schema

See `build_audit_report()` in `human/store_audit.py`.
Top-level keys: `store_url`, `store_name`, `page_count`, `scores`,
`per_page`, `findings`.

---

## Safety & Cost Guardrails

- **Credit check**: Always call `web_access_sitemap_quote` before
  `web_access_sitemap_start`.  Confirm with user if cost exceeds 50
  credits.
- **Page cap**: Limit full-store audits to 20 pages max.  If the
  sitemap returns more, pick the most important (homepage, product
  pages, pricing, about).
- **Competitor cap**: Max 5 competitors per landscape analysis.
- **Rate limiting**: Space `generate_report()` calls to avoid
  hammering target sites.  The pipeline's browser capture already has
  built-in delays.
- **User confirmation**: The `web_access_sitemap_start` and any
  `web_access_interact` / `web_access_request` calls require user
  confirmation per MCP server instructions.

---

## Module Reference

| Module | Key Functions |
|--------|--------------|
| `human.competitive_landscape` | `extract_scores`, `load_competitor_scans`, `compare_scores`, `build_landscape_report` |
| `human.store_audit` | `load_page_scans`, `aggregate_scores`, `cross_page_findings`, `build_audit_report` |
| `human.output.scan_result` | `build_scan_result` (accepts optional `landscape` kwarg) |
| `human.visualization.report` | `generate_report` (unchanged — called per-URL) |
