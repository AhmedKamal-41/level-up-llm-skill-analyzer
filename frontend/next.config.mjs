// Same-origin API proxy: the browser only ever talks to this Next.js origin, and
// /api/:path* is forwarded to the FastAPI backend at /:path*. That keeps the session
// cookies first-party (SameSite=Lax works) and lets Google's registered callback be
// https://skillbridge.cv/api/auth/google/callback.
//
// API_PROXY_TARGET is the backend's base URL (no trailing /api). It is server-only and
// is read when `next build` runs — rewrites are baked into the build output — so it
// must be set as a build-time variable in production.
//
// Local dev keeps working either way: the default target is the local backend, and
// lib/api/base.ts still defaults to calling http://localhost:8000 directly when
// NEXT_PUBLIC_API_URL is unset.

const apiProxyTarget = (process.env.API_PROXY_TARGET ?? "http://localhost:8000").replace(
  /\/+$/,
  "",
);

if (
  process.env.NODE_ENV === "production" &&
  process.env.NEXT_PUBLIC_API_URL?.startsWith("/") &&
  !process.env.API_PROXY_TARGET
) {
  throw new Error(
    "NEXT_PUBLIC_API_URL is a same-origin path but API_PROXY_TARGET is not set — " +
      "/api would be proxied to localhost. Set API_PROXY_TARGET to the backend URL.",
  );
}

/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  // A proxied production build must send browser requests to the origin that owns
  // the session and guest cookies, even if an older Railway variable names the API host.
  env: process.env.NODE_ENV === "production" && process.env.API_PROXY_TARGET
    ? { NEXT_PUBLIC_API_URL: "/api" }
    : {},
  async redirects() {
    return [{ source: "/pricing", destination: "/", permanent: true }];
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiProxyTarget}/:path*` }];
  },
};

export default nextConfig;
