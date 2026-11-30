export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const backendOrigin = 'https://api.quizora.online';

    // Handle CORS preflight for /api/* paths
    if (url.pathname.startsWith('/api/') && request.method === 'OPTIONS') {
      return new Response(null, {
        status: 204,
        headers: {
          'Access-Control-Allow-Origin': '*',
          'Access-Control-Allow-Methods': 'GET, POST, PUT, DELETE, PATCH, OPTIONS',
          'Access-Control-Allow-Headers': 'Content-Type, Authorization, Accept, X-User-Phone, X-Requested-With',
          'Access-Control-Max-Age': '86400',
        }
      });
    }

    // Proxy API requests through the stable Cloudflare Tunnel hostname.
    if (url.pathname.startsWith('/api/')) {
      try {
        const targetUrl = new URL(url.pathname + url.search, backendOrigin);
        const forwardHeaders = new Headers(request.headers);
        forwardHeaders.delete('host');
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
        const response = await fetch(proxyRequest);
        if (response.status >= 500) {
          return new Response(JSON.stringify({
            ok: false,
            message: 'الخادم الرئيسي غير متاح حالياً. تأكد من تشغيل خادم QUIZORA.',
            retry: true
          }), {
            status: 503,
            headers: {
              'Content-Type': 'application/json; charset=utf-8',
              'Access-Control-Allow-Origin': url.origin,
              'Retry-After': '5'
            }
          });
        }
        const newHeaders = new Headers(response.headers);
        newHeaders.set('Access-Control-Allow-Origin', url.origin);

        const contentType = response.headers.get('content-type') || '';
        if (response.status === 403 && contentType.includes('text/html')) {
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
        console.error('API tunnel proxy failed:', err);
        return new Response(JSON.stringify({
          ok: false,
          message: 'تعذّر الاتصال بالخادم الرئيسي. تحقّق من تشغيل خادم QUIZORA.',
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
