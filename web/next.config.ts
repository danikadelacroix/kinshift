import type { NextConfig } from "next";

// The production build is a folder of static files that the API serves itself
// (spec 003, 3.4). In development, `next dev` passes /api to the local API.
const production = process.env.NODE_ENV === "production";

const nextConfig: NextConfig = {
  ...(production
    ? { output: "export" as const }
    : {
        async rewrites() {
          return [{ source: "/api/:path*", destination: "http://localhost:8765/api/:path*" }];
        },
      }),
  turbopack: {
    rules: {
      "*.css": { loaders: ["@tailwindcss/turbopack"], as: "*.css" },
    },
  },
};

export default nextConfig;
