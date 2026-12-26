/** @type {import('next').NextConfig} */
const backend = process.env.NEXT_BACKEND_URL;
const nextConfig = {
  skipTrailingSlashRedirect: true,
  // When NEXT_BACKEND_URL is set, proxy REST to the FastAPI backend.
  // Otherwise, Next.js App Router /api/v1/* routes serve the unified webapp.
  async rewrites() {
    if (!backend) return [];
    // API route handlers exist in the standalone demo. beforeFiles is required
    // when a real backend is configured; otherwise those local handlers win.
    return {
      beforeFiles: [{ source: "/api/v1/:path*", destination: `${backend}/api/v1/:path*` }],
      afterFiles: [],
      fallback: [],
    };
  },
};
export default nextConfig;
