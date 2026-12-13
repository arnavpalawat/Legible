// Netlify Blobs for the live demo's rate limits (mcp/src/site-demo.ts, served by mcp/netlify/functions/site-demo.ts).
// It lives here because this package has @netlify/blobs 11 (create-only writes, `onlyIfNew`); @legible/mcp pins 8.
import { getStore } from "@netlify/blobs";

export function siteDemoKv() {
  const store = getStore({ name: "legible-site-demo", consistency: "strong" });
  return {
    get: (key: string): Promise<unknown> => store.get(key, { type: "json" }),
    set: async (key: string, value: unknown) => { await store.setJSON(key, value); },
    claim: async (key: string) => {
      if ((await store.get(key)) !== null) return false;
      // Create-only, so two racing claims cannot both win. Some runtimes (netlify dev's local blobs) return nothing
      // here: then the read above is the check (best effort).
      const r = (await store.setJSON(key, 1, { onlyIfNew: true })) as { modified?: boolean } | undefined;
      return typeof r?.modified === "boolean" ? r.modified : true;
    },
  };
}
