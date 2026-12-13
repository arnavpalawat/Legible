// The demo's Accept changes / Versions on the live site, for one store (DesignForge): /api/site/*. See src/site-demo.ts
// for the hard limits. Env: SITE_DEMO_WHOP_API_KEY, SITE_DEMO_APP_ID, SITE_DEMO_DRAFT_BUILD, SITE_DEMO_ORIGINAL_BUILD,
// SITE_DEMO_URL, SITE_DEMO_FIX_TEXT, optional SITE_DEMO_FIX_FIND / SITE_DEMO_PASSCODE, kill switch SITE_DEMO_OFF=1.
import { getStore } from "@netlify/blobs";
import { makeSiteDemo, type Kv } from "../../src/site-demo.ts";

function blobsKv(): Kv {
  const store = getStore({ name: "legible-site-demo", consistency: "strong" });
  return {
    get: (key) => store.get(key, { type: "json" }),
    set: async (key, value) => { await store.setJSON(key, value); },
  };
}

export default (req: Request) => makeSiteDemo({ env: process.env, kv: blobsKv() })(req);

export const config = { path: ["/api/site/*"] };
