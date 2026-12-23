// Small helpers shared by every function. No dependencies.
export function json(status, body, extra = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store', 'x-content-type-options': 'nosniff', ...extra },
  });
}
export const error = (status, message, extra) => json(status, { ok: false, error: message }, extra);

export async function readJson(req, maxBytes = 4096) {
  const text = await req.text();
  if (text.length > maxBytes) throw Object.assign(new Error('request too large'), { status: 413 });
  try { const v = JSON.parse(text || '{}'); if (v === null || typeof v !== 'object' || Array.isArray(v)) throw 0; return v; }
  catch { throw Object.assign(new Error('body must be a JSON object'), { status: 400 }); }
}
export function clientIp(req) {
  return (req.headers.get('x-nf-client-connection-ip') || (req.headers.get('x-forwarded-for') || '').split(',')[0] || 'unknown').trim();
}
export function methodNotAllowed(allowed) {
  return error(405, 'method not allowed', { allow: allowed });
}
