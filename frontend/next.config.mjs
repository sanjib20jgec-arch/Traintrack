/** @type {import('next').NextConfig} */
const backend = process.env.NEXT_BACKEND_URL || "http://127.0.0.1:8000";
const nextConfig = {
  // Hosted preview proxies serve the app from a generated hostname
  // (e.g. 3000-<sandbox>.e2b.app); Next's dev server otherwise treats those
  // requests as cross-origin and warns/blocks /_next/* resources.
  allowedDevOrigins: ["*.e2b.app", "*.e2b.dev", "*.e2b.run", "*.vercel.app"],
  // REST is proxied server-side so browser code only ever uses relative
  // URLs (works on localhost and behind a hosted preview proxy alike).
  async rewrites() {
    return [{ source: "/api/v1/:path*", destination: `${backend}/api/v1/:path*` }];
  },
};
export default nextConfig;
