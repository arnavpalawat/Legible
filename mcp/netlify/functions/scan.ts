// The page's scan API: https://<site>/api/scan. The code is in site/src/api.ts; Netlify only looks for functions here.
export { default } from "../../../site/src/api.ts";

export const config = { path: ["/api/scan", "/api/scan/*"] };  // literal here: Netlify reads it from this file
