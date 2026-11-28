export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    // Proxy all /api/* requests to the backend tunnel
    if (url.pathname.startsWith('/api/')) {
      const targetUrl = new URL(request.url);
      targetUrl.hostname = 'api.quizora.online';
      targetUrl.protocol = 'https:';

      const forwardHeaders = new Headers(request.headers);
      forwardHeaders.set('Host', 'api.quizora.online');

      const proxyRequest = new Request(targetUrl.toString(), {
        method: request.method,
        headers: forwardHeaders,
        body: (request.method !== 'GET' && request.method !== 'HEAD') ? request.body : undefined,
        redirect: 'follow',
      });

      try {
        const response = await fetch(proxyRequest);
        return response;
      } catch (err) {
        return new Response(JSON.stringify({ ok: false, message: "فشل الاتصال بالخادم الرئيسي: " + err.message }), {
          status: 502,
          headers: {
            "Content-Type": "application/json; charset=utf-8",
            "Access-Control-Allow-Origin": "*"
          }
        });
      }
    }

    // Serve static files via Cloudflare Pages assets
    return env.ASSETS.fetch(request);
  }
};
