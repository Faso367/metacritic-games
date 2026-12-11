export default defineEventHandler(async (event) => {
  const request = getRequestURL(event)
  const path = request.pathname
  const method = getMethod(event)
  const allowed =
    (method === 'GET' && /^(?:\/api\/(?:health|status|games)|\/api\/games\/[^/]+)$/.test(path)) ||
    (method === 'POST' && path === '/api/runs')

  if (!allowed) {
    throw createError({ statusCode: 404, statusMessage: 'API route not found' })
  }

  setResponseHeader(event, 'Cache-Control', 'no-store')
  let upstream: Response
  try {
    const target = new URL(path + request.search, useRuntimeConfig(event).apiBase)
    upstream = await fetch(target, {
      method,
      redirect: 'manual',
      headers: { Accept: 'application/json' },
      signal: AbortSignal.timeout(8_000),
    })
  } catch {
    throw createError({ statusCode: 502, statusMessage: 'Backend unavailable' })
  }

  if (upstream.status >= 300 && upstream.status < 400) {
    throw createError({ statusCode: 502, statusMessage: 'Unexpected backend redirect' })
  }

  // Forward the response status and JSON without publishing upstream headers.
  setResponseStatus(event, upstream.status)
  setResponseHeader(event, 'Content-Type', upstream.headers.get('content-type') ?? 'application/json')
  return upstream.body
})
