import type { NextConfig } from "next";

const backendOrigin = process.env.BACKEND_URL ?? "http://127.0.0.1:8001";

const nextConfig: NextConfig = {
  turbopack: {
    root: __dirname,
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  async rewrites() {
    return [
      { source: "/api/v1/:path*", destination: `${backendOrigin}/api/v1/:path*` },
      { source: "/health", destination: `${backendOrigin}/health` },
      { source: "/ready", destination: `${backendOrigin}/ready` },
      { source: "/metrics", destination: `${backendOrigin}/metrics` },
    ];
  },
};

export default nextConfig;
