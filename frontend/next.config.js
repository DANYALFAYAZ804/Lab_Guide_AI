/** @type {import('next').NextConfig} */
const backend = process.env.BACKEND_URL || "http://127.0.0.1:8000";
module.exports = {
  // Allow the Arena live-preview origin in dev (server-side rewrite below means
  // the browser only ever calls relative /api URLs, never localhost directly).
  allowedDevOrigins: ["*"],
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backend}/api/:path*` }];
  },
};
