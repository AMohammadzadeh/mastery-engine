import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  agentRules: false,
  devIndicators: false,
  experimental: { proxyTimeout: 15 * 60 * 1000 },
  async rewrites() {
    const backend = process.env.MASTERY_REST_URL ?? "http://127.0.0.1:8001";
    return [{ source: "/api/mastery/:path*", destination: `${backend}/:path*` }];
  },
};

export default nextConfig;
