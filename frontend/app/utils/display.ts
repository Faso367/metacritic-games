import type { EnrichmentStatus, Game, Run, WorkerStatus } from '~/api/contract'

const number = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 1 })
const gamePlural = new Intl.PluralRules('ru-RU')
const localDateTime = new Intl.DateTimeFormat('ru-RU', {
  timeZone: 'Asia/Yekaterinburg',
  day: 'numeric',
  month: 'long',
  hour: '2-digit',
  minute: '2-digit',
})

const statuses: Record<Run['status'] | WorkerStatus['status'], string> = {
  idle: 'Ожидание',
  queued: 'В очереди',
  running: 'Выполняется',
  completed: 'Завершена',
  error: 'Партия остановлена',
}

export function formatScore(score: number | null, missing = '—') {
  return score === null ? missing : number.format(score)
}

export function gameCount(count: number) {
  const form = gamePlural.select(count)
  return `${count} ${form === 'one' ? 'игра' : form === 'few' ? 'игры' : 'игр'}`
}

export function catalogScoreLabel(game: Game, platform: string) {
  if (platform) return platform
  const ratedPlatforms = game.platforms.filter(entry => entry.metascore !== null).length
  if (!ratedPlatforms) return 'Нет Metascore'
  return `Среднее по ${ratedPlatforms} ${ratedPlatforms === 1 ? 'платформе' : 'платформам'}`
}

export function formatRunTime(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : localDateTime.format(date)
}

export function statusLabel(status: Run['status'] | WorkerStatus['status']) {
  return statuses[status]
}

export function runIsCollecting(run: Run | null | undefined) {
  return !!run && (run.status === 'queued' || run.status === 'running')
    && (run.target === 0 || run.processed < run.target)
}

export function runNotice(run: Run) {
  const failed = run.failures > 0 ? run.failures : null
  const part = failed !== null ? gamePlural.select(failed) : null
  const cards = part === 'one' ? 'карточку' : part === 'few' ? 'карточки' : 'карточек'
  const failedCards = failed !== null ? `Не удалось загрузить ${number.format(failed)} ${cards}.` : ''

  if (run.status === 'error') {
    if (run.error_code === 'discovery_failed') return 'Не удалось получить список игр из источника.'
    if (run.error_code === 'consecutive_failures') {
      return `Сбор прерван после нескольких сбоев подряд. ${failedCards}`.trim()
    }
    return failedCards || 'Возник сбой при сборе карточек.'
  }

  if (!run.error_code) return null
  const notice = failedCards || 'При загрузке карточек возник сбой.'
  return run.status === 'running' ? `${notice} Сбор продолжается.` : notice
}

export function reviewMessage(status: EnrichmentStatus) {
  switch (status) {
    case 'pending': return 'Резюме готовится.'
    case 'error': return 'Не удалось обновить резюме.'
    case 'unavailable': return 'Резюме недоступно.'
    default: return 'Резюме пока нет.'
  }
}

export function letsplayMessage(status: EnrichmentStatus | undefined) {
  switch (status) {
    case 'pending': return 'Готовим заключение по видео.'
    case 'unavailable': return 'Подходящий летсплей не найден.'
    case 'error': return 'Не удалось обновить сведения о летсплее.'
    default: return 'Сведения о летсплее пока отсутствуют.'
  }
}

export function responseStatus(error: unknown) {
  if (typeof error === 'object' && error && 'statusCode' in error) {
    return error.statusCode
  }
}
