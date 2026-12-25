/** @type {import('next').NextConfig} */
const backend = process.env.NEXT_BACKEND_URL || "http://127.0.0.1:8000";
const nextConfig = {
  skipTrailingSlashRedirect: true,
  // REST is proxied server-side so browser code only ever uses relative
  // URLs (works on localhost and behind a hosted preview proxy alike).
  async rewrites() {
    return [{ source: "/api/v1/:path*", destination: `${backend}/api/v1/:path*` }];
  },
};
export default nextConfig;
