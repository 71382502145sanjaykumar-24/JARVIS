/**
 * Cloudflare Worker for JARVIS
 * Serves static frontend assets from ./public and proxies /api/* to the Python backend.
 */
const VERCEL_API_ORIGIN = "https://jarvis-sigma-blue-29.vercel.app";

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (url.pathname.startsWith("/api/")) {
      const targetUrl = `${VERCEL_API_ORIGIN}${url.pathname}${url.search}`;
      const proxyReq = new Request(targetUrl, {
        method: request.method,
        headers: request.headers,
        body: request.method !== "GET" && request.method !== "HEAD" ? request.body : undefined,
      });
      const resp = await fetch(proxyReq);
      const newHeaders = new Headers(resp.headers);
      newHeaders.set("Access-Control-Allow-Origin", "*");
      return new Response(resp.body, {
        status: resp.status,
        statusText: resp.statusText,
        headers: newHeaders,
      });
    }

    if (env.ASSETS) {
      return env.ASSETS.fetch(request);
    }

    return new Response("Not Found", { status: 404 });
  },
};
