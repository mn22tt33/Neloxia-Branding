export async function onRequest(context) {
  const url = new URL(context.request.url);
  const targetUrl = new URL(context.request.url);
  targetUrl.hostname = 'api.quizora.online';
  targetUrl.protocol = 'https:';

  const forwardHeaders = new Headers(context.request.headers);
  forwardHeaders.set('Host', 'api.quizora.online');

  const proxyReq = new Request(targetUrl.toString(), {
    method: context.request.method,
    headers: forwardHeaders,
    body: (context.request.method !== 'GET' && context.request.method !== 'HEAD') ? context.request.body : undefined,
    redirect: 'follow',
  });

  try {
    const res = await fetch(proxyReq);
    return res;
  } catch (err) {
    return new Response(JSON.stringify({ ok: false, message: "فشل وسيط الـ API: " + err.message }), {
      status: 502,
      headers: { "Content-Type": "application/json; charset=utf-8" }
    });
  }
}
