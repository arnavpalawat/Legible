// Netlify Blobs for the live demo's rate limits (mcp/src/site-demo.ts, served by mcp/netlify/functions/site-demo.ts).
// It lives here because this package has @netlify/blobs 11 (create-only writes, `onlyIfNew`); @legible/mcp pins 8.
import { getStore } from "@netlify/blobs";

export function siteDemoKv() {
  const store = getStore({ name: "legible-site-demo", consistency: "strong" });
  return {
    get: (key: string): Promise<unknown> => store.get(key, { type: "json" }),
    set: async (key: string, value: unknown) => { await store.setJSON(key, value); },
    claim: async (key: string) => (await store.setJSON(key, 1, { onlyIfNew: true })).modified,
  };
}
