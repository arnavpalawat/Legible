# DeskTangle A: a Whop website for the ad test

A = your DeskTangle page with the four planted problems of our seeded copy (each only removes or vaguens text your page shows): Each pack card's visible spec line loses its clip count ('Kraft box · 12 clips · Graphite or Sand' becomes 'Kraft box · Graphite or Sand').; The 'Compare packs' table drops its Clips column and keeps Pack and Price, so the one place that lines the three packs up no longer says how many clips each has.; Inside each card's collapsed 'What's included' list, the clip line loses its number ('12 magnetic clips' becomes 'Magnetic clips'). The other lines (mounting plates, cable fit, placement card, cable labels) are unchanged.; The hero's link to the packs reads 'Learn more' instead of 'Shop kits'. Same link, same target (#packs), same place and style..

The ad test sends one ad to this site and another ad to the other one (desktangle-b). Applied by you,
never by us; your live store stays as it is.

1. **Copy your repo** (never edit the live store's): `cp -r ~/desktangle ~/desktangle-a`
2. **Apply the edits:** `python apply_edits.py ~/desktangle-a` (dry run), then
   `python apply_edits.py ~/desktangle-a --write`. It refuses and prints the mismatch if any find text is not
   found exactly once; post that output on issue #1.
3. **Add the tracker tag** from `tracker.html` before `</head>` (or at the end of `<body>`), with `COLLECTOR_URL`
   replaced by the URL Krish or you get from `.venv/bin/modal deploy adtest/collector.py`. It shows the visible
   notice "Design study: this page records scrolling, pointer movement and clicks under a random ID. No typing,
   name, email or IP address is stored." with a link to the privacy page.
4. **Deploy as a new Whop website** (a new app/subdomain, e.g. `desktangle-a`): `whop apps deploy`. Keep
   checkout unavailable ("Orders are unavailable"), exactly as on your store: nobody may be charged.
5. **Post the URL on issue #1.** Before any ad runs, `adtest/verify_deployed.py` checks that the deployed text
   equals `preview/` and `adtest/launch.sh` refuses if it does not.

`preview/index.html` is our built copy of this variant: open it to see what the deployed page should say.
