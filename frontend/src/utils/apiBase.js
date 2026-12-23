// Vercel forwards the configured Render origin under /api. Keeping this
// same-origin lets browsers store the HttpOnly refresh cookie even when
// cross-site cookies are blocked. Other HTTPS deployments remain configurable.
export function productionApiBase(value, proxyTarget, onVercel) {
  const message = 'Set VITE_API_BASE_URL to an HTTPS API URL ending in /api.'
  if (value === '/api') return value
  let url
  try {
    url = new URL(value)
  } catch {
    throw new Error(message)
  }
  if (url.protocol !== 'https:' || url.username || url.password ||
      url.search || url.hash || !url.pathname.match(/\/api\/?$/)) {
    throw new Error(message)
  }
  const base = url.href.replace(/\/$/, '')
  return onVercel && proxyTarget === base + '/:path*' ? '/api' : base
}
