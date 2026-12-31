import type { NextConfig } from "next";

// The browser only talks to this app, so the sign-in cookie stays on one address.
// Read when the app is built.
const api = process.env.API_ADDRESS ?? "http://127.0.0.1:8000";

const config: NextConfig = {
  output: "standalone",
  // Next keeps only the first 10 MB of what it passes on. A document can have 50 MB, and the API
  // refuses a larger one itself.
  experimental: { proxyClientMaxBodySize: "64mb" },
  rewrites: async () => [
    { source: "/api/:path*", destination: `${api}/:path*` },
  ],
};

export default config;
