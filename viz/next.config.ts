import type { NextConfig } from "next";

// LEGIBLE_VIZ_BASE=/loop builds static files to serve under that path on the site (demo mode only: no loop server there).
const base = process.env.LEGIBLE_VIZ_BASE;

const nextConfig: NextConfig = {
  ...(base && { output: "export" as const, basePath: base, trailingSlash: true, env: { NEXT_PUBLIC_BASE_PATH: base } }),
  devIndicators: false,  // the dev badge sat on top of the budget bar
  cacheComponents: !base,  // neither is supported in a static export
  partialPrefetching: !base,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
