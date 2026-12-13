# DeskTangle B: a Whop website for the ad test

B = the AGENT-DESIGNED FULL FIX (written by Claude on Krish's instruction; not the loop's output): your original page, so none of the four planted problems, plus a visible redesign of the packs built only from your catalog: the hero link says 'Shop kits: packs of 6, 12 or 24 clips'; each card shows its clip count as a large headline and its price per clip under the price; a 'Best value per clip' badge on the Studio Kit (the cheapest per clip); and a line under the packs: 'Need more than 24 clips? Set Quantity to 2 or more on any pack.'

The ad test sends one ad to this site and another ad to the other one (desktangle-a). Applied by you,
never by us; your live store stays as it is.

1. **Copy your repo** (never edit the live store's): `cp -r ~/desktangle ~/desktangle-b`
2. **Apply the edits:** `python apply_edits.py ~/desktangle-b` (dry run), then
   `python apply_edits.py ~/desktangle-b --write`. It refuses and prints the mismatch if any find text is not
   found exactly once; post that output on issue #1.
3. **Add the tracker tag** from `tracker.html` before `</head>` (or at the end of `<body>`), with `COLLECTOR_URL`
   replaced by the URL Krish or you get from `.venv/bin/modal deploy adtest/collector.py`. It shows the visible
   notice "Design study: this page records scrolling, pointer movement and clicks under a random ID. No typing,
   name, email or IP address is stored." with a link to the privacy page.
4. **Deploy as a new Whop website** (a new app/subdomain, e.g. `desktangle-b`): `whop apps deploy`. Keep
   checkout unavailable ("Orders are unavailable"), exactly as on your store: nobody may be charged.
5. **Post the URL on issue #1.** Before any ad runs, `adtest/verify_deployed.py` checks that the deployed text
   equals `preview/` and `adtest/launch.sh` refuses if it does not.

`preview/index.html` is our built copy of this variant: open it to see what the deployed page should say.
