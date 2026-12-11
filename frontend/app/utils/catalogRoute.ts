import type { LocationQuery, LocationQueryRaw } from 'vue-router'
import type { CatalogFilters } from '~/api/contract'

export function readFilters(query: LocationQuery): CatalogFilters {
  return {
    q: typeof query.q === 'string' ? query.q : '',
    platform: typeof query.platform === 'string' ? query.platform : '',
    sort: query.sort === 'title' ? 'title' : 'rating',
  }
}

export function filterQuery(filters: CatalogFilters): LocationQueryRaw {
  return {
    q: filters.q || undefined,
    platform: filters.platform || undefined,
    sort: filters.sort === 'title' ? 'title' : undefined,
  }
}

export function gamePath(slug: string) {
  return `/games/${encodeURIComponent(slug)}`
}
