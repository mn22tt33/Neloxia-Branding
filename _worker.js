export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    // Handle CORS preflight for /api/* paths
    if (url.pathname.startsWith('/api/') && request.method === 'OPTIONS') {
      return new Response(null, {
        status: 204,
        headers: {
          'Access-Control-Allow-Origin': '*',
          'Access-Control-Allow-Methods': 'GET, POST, PUT, DELETE, PATCH, OPTIONS',
          'Access-Control-Allow-Headers': 'Content-Type, Authorization, Accept, ngrok-skip-browser-warning, X-Requested-With',
          'Access-Control-Max-Age': '86400',
        }
      });
    }

    // Proxy all /api/* requests server-side to the backend tunnel
    // This bypasses Cloudflare Under Attack Mode challenge for API calls
    if (url.pathname.startsWith('/api/')) {
      const targetUrl = new URL(request.url);
      targetUrl.hostname = 'api.quizora.online';
      targetUrl.protocol = 'https:';

      const forwardHeaders = new Headers(request.headers);
      forwardHeaders.set('Host', 'api.quizora.online');
      // Remove Cloudflare challenge-related headers to prevent loop
      forwardHeaders.delete('cf-connecting-ip');
      forwardHeaders.delete('cf-ipcountry');
      forwardHeaders.delete('cf-ray');
      forwardHeaders.delete('cf-visitor');
      // Pass through the real client IP for IP-based auth
      const clientIP = request.headers.get('cf-connecting-ip') || request.headers.get('x-forwarded-for') || '';
      forwardHeaders.set('X-Real-IP', clientIP);
      forwardHeaders.set('X-Forwarded-For', clientIP);

      const proxyRequest = new Request(targetUrl.toString(), {
        method: request.method,
        headers: forwardHeaders,
        body: (request.method !== 'GET' && request.method !== 'HEAD') ? request.body : undefined,
        redirect: 'manual',
      });

      try {
        const response = await fetch(proxyRequest);
        
        // Clone the response and add CORS headers
        const newHeaders = new Headers(response.headers);
        newHeaders.set('Access-Control-Allow-Origin', '*');
        newHeaders.set('Access-Control-Allow-Methods', 'GET, POST, PUT, DELETE, PATCH, OPTIONS');
        newHeaders.set('Access-Control-Allow-Headers', 'Content-Type, Authorization, Accept, ngrok-skip-browser-warning');

        // If backend returned a Cloudflare challenge page (HTML instead of JSON),
        // return a friendly JSON error instead
        const contentType = response.headers.get('content-type') || '';
        if ((response.status === 403 || response.status === 503) && contentType.includes('text/html')) {
          return new Response(JSON.stringify({
            ok: false,
            message: 'الخادم قيد الحماية، يرجى المحاولة بعد لحظات',
            retry: true
          }), {
            status: 503,
            headers: {
              'Content-Type': 'application/json; charset=utf-8',
              'Access-Control-Allow-Origin': '*',
              'Retry-After': '3'
            }
          });
        }

        return new Response(response.body, {
          status: response.status,
          statusText: response.statusText,
          headers: newHeaders,
        });
      } catch (err) {
        return new Response(JSON.stringify({
          ok: false,
          message: 'فشل الاتصال بالخادم الرئيسي: ' + err.message,
          retry: true
        }), {
          status: 502,
          headers: {
            'Content-Type': 'application/json; charset=utf-8',
            'Access-Control-Allow-Origin': '*'
          }
        });
      }
    }

    // Serve static files via Cloudflare Pages assets
    return env.ASSETS.fetch(request);
  }
};
