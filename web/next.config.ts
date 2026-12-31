import type { NextConfig } from "next";

// The browser only talks to this app, so the sign-in cookie stays on one address.
// Read when the app is built.
const api = process.env.API_ADDRESS ?? "http://127.0.0.1:8000";

const config: NextConfig = {
  output: "standalone",
  rewrites: async () => [
    { source: "/api/:path*", destination: `${api}/:path*` },
  ],
};

export default config;
