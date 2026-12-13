import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // /api/whop/* (Sign in with Whop, Legible Pro) lives in the MCP server: `npm --prefix mcp run dev` (port 8787).
  // Proxied so the session cookie stays first-party, as on Netlify where both share one origin.
  server: {
    port: 5199,
    strictPort: true,
    proxy: { "/api": { target: process.env.LEGIBLE_API_PROXY ?? "http://localhost:8787", xfwd: true } },
  },
  build: { outDir: "dist", sourcemap: false },
});
