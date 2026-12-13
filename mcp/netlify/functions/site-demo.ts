// The demo's Accept changes / Versions on the live site, for one store: /api/site/*. See src/site-demo.ts for the
// hard limits. Env: SITE_DEMO_WHOP_API_KEY, SITE_DEMO_APP_ID, SITE_DEMO_DRAFT_BUILD, SITE_DEMO_ORIGINAL_BUILD,
// SITE_DEMO_URL, SITE_DEMO_FIX_TEXT, optional SITE_DEMO_FIX_FIND / SITE_DEMO_PASSCODE, kill switch SITE_DEMO_OFF=1.
// scripts/site-demo-setup.sh sets them all.
import { makeSiteDemo } from "../../src/site-demo.ts";
import { siteDemoKv } from "../../../site/src/site-demo-kv.ts";

export default (req: Request) => makeSiteDemo({ env: process.env, kv: siteDemoKv() })(req);

export const config = { path: ["/api/site/*"] };  // literal here: Netlify reads it from this file
