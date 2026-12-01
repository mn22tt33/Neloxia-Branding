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

    if (url.pathname === '/site_status.json' && request.method === 'GET') {
      const assetResponse = await env.ASSETS.fetch(request);
      let savedStatus = {};
      try {
        savedStatus = await assetResponse.clone().json();
      } catch (_) {}

      try {
        const healthUrl = new URL('/api/health', backendOrigin);
        healthUrl.searchParams.set('_t', Date.now().toString());
        const healthResponse = await fetch(healthUrl.toString(), {
          headers: { 'Accept': 'application/json', 'ngrok-skip-browser-warning': '1' },
          cache: 'no-store',
        });
        const health = await healthResponse.json();
        if (health && typeof health.maintenance === 'boolean' &&
            (healthResponse.ok || health.maintenance)) {
          return new Response(JSON.stringify({
            ...savedStatus,
            enabled: !health.maintenance,
          }), {
            status: 200,
            headers: {
              'Content-Type': 'application/json; charset=utf-8',
              'Cache-Control': 'no-store, no-cache, must-revalidate, max-age=0',
              'CDN-Cache-Control': 'no-store',
            },
          });
        }
      } catch (err) {
        console.error('Live site status lookup failed:', err);
      }

      return assetResponse;
    }

    // Proxy API requests through the configured Cloudflare Tunnel hostname.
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
            message: 'الخادم الرئيسي غير متاح حالياً. حاول مرة أخرى بعد قليل.',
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
          message: 'تعذّر الاتصال بالخادم الرئيسي. حاول مرة أخرى بعد قليل.',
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
