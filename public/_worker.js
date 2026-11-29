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
      try {
        const statusUrl = new URL('/site_status.json', request.url);
        const statusResponse = await env.ASSETS.fetch(new Request(statusUrl.toString(), {
          headers: { Accept: 'application/json' },
        }));
        if (!statusResponse.ok) {
          throw new Error(`site_status.json returned ${statusResponse.status}`);
        }
        const status = await statusResponse.json();
        const tunnel = new URL(status.tunnel);
        if (
          tunnel.protocol !== 'https:' ||
          !/^[a-z0-9-]+\.(trycloudflare\.com|ngrok-free\.dev|ngrok-free\.app|ngrok\.io)$/i.test(tunnel.hostname)
        ) {
          throw new Error('site_status.json does not contain a valid HTTPS tunnel');
        }

        const targetUrl = new URL(url.pathname + url.search, tunnel.origin);
        const forwardHeaders = new Headers(request.headers);
        forwardHeaders.set('ngrok-skip-browser-warning', '1');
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
        const newHeaders = new Headers(response.headers);
        newHeaders.set('Access-Control-Allow-Origin', url.origin);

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
        console.error('API tunnel proxy failed:', err);
        return new Response(JSON.stringify({
          ok: false,
          message: 'تعذّر الوصول إلى نفق الخادم. تحقّق من حالة الموقع ورابط النفق.',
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
