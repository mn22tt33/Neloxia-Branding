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
    if (url.pathname.startsWith('/api/')) {
      const targetUrl = new URL(request.url);
      targetUrl.hostname = 'api.quizora.online';
      targetUrl.protocol = 'https:';

      const forwardHeaders = new Headers(request.headers);
      forwardHeaders.set('Host', 'api.quizora.online');
      forwardHeaders.delete('cf-connecting-ip');
      forwardHeaders.delete('cf-ipcountry');
      forwardHeaders.delete('cf-ray');
      forwardHeaders.delete('cf-visitor');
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
        const newHeaders = new Headers(response.headers);
        newHeaders.set('Access-Control-Allow-Origin', '*');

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

    // Serve static files
    return env.ASSETS.fetch(request);
  }
};
