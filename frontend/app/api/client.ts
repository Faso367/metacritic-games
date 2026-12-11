import type { CatalogFilters, CatalogResponse, GameDetail, ProcessingStatus } from './contract'

export function useGamesApi() {
  const request = useRequestFetch()

  return {
    games: (query: CatalogFilters, signal?: AbortSignal) =>
      request<CatalogResponse>('/api/games', { query, signal, retry: 0 }),
    game: (slug: string, signal?: AbortSignal) =>
      request<GameDetail>(`/api/games/${encodeURIComponent(slug)}`, { signal, retry: 0 }),
    status: (signal?: AbortSignal) =>
      request<ProcessingStatus>('/api/status', { signal, retry: 0 }),
    run: () => request<ProcessingStatus>('/api/runs', { method: 'POST', retry: 0 }),
  }
}
