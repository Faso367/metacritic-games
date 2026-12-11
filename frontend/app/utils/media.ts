interface VideoSource {
  href: string
  embed: string | null
  externalLabel: string
}

const youtubeHosts = new Set([
  'youtube.com', 'www.youtube.com', 'm.youtube.com',
  'youtube-nocookie.com', 'www.youtube-nocookie.com', 'youtu.be',
])

export function webUrl(value: string | null | undefined) {
  if (!value) return null
  try {
    const url = new URL(value)
    if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password) return null
    return url
  } catch {
    return null
  }
}

export function videoSource(value: string | null | undefined, youtubeOnly = false): VideoSource | null {
  const url = webUrl(value)
  if (!url || url.protocol !== 'https:' || url.port) return null

  if (youtubeHosts.has(url.hostname)) {
    const id = url.hostname === 'youtu.be'
      ? url.pathname.slice(1)
      : url.pathname === '/watch'
        ? url.searchParams.get('v')
        : url.pathname.match(/^\/(?:embed|shorts|live)\/([\w-]+)\/?$/)?.[1]

    if (!id || !/^[\w-]{11}$/.test(id)) return null
    return {
      href: `https://www.youtube.com/watch?v=${id}`,
      embed: `https://www.youtube.com/embed/${id}?autoplay=1`,
      externalLabel: 'Открыть на YouTube ↗',
    }
  }

  if (youtubeOnly) return null

  if (url.hostname === 'cdn.jwplayer.com' && /^\/players\/[a-z\d-]+\.html$/i.test(url.pathname)) {
    return {
      href: url.origin + url.pathname,
      embed: url.origin + url.pathname,
      externalLabel: 'Открыть у источника ↗',
    }
  }

  if (url.hostname === 'store.steampowered.com' && /^\/app\/\d+(?:\/|$)/.test(url.pathname)) {
    return { href: url.origin + url.pathname, embed: null, externalLabel: 'Открыть в Steam ↗' }
  }

  return null
}
