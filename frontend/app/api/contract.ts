import type { components } from './generated/schema'

type Schemas = components['schemas']

export type PlatformScore = Schemas['Platform']
export type GameDetail = Schemas['GameDetailResponse']
export type ProcessingStatus = Omit<Schemas['StatusResponse'], 'run'> & { run: Run | null }
export type WorkerStatus = Schemas['WorkerStatus']
export type EnrichmentStatus = GameDetail['review_status']

export type CatalogSort = 'rating' | 'title' | 'updated'
export interface CatalogFilters {
  q: string
  platform: string
  sort: CatalogSort
  limit?: number
}

export type RunFailureCode = 'game_fetch_failed' | 'discovery_failed' | 'consecutive_failures'
export type Run = {
  id: number
  status: 'queued' | 'running' | 'completed' | 'error'
  processed: number
  target: number
  failures: number
  error_code: RunFailureCode | null
}

export type Game = {
  slug: string
  title: string
  developer: string | null
  cover_url: string | null
  platforms: PlatformScore[]
  rating: number | null
  catalog_score: number | null
  updated_at: string
}
export type CatalogResponse = Omit<Schemas['GamesResponse'], 'items'> & { items: Game[] }
