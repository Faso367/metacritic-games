<script setup lang="ts">
import { useGamesApi } from '~/api/client'
import { filterQuery, gamePath, readFilters } from '~/utils/catalogRoute'
import { formatRunTime, runIsCollecting, runNotice, statusLabel } from '~/utils/display'

useHead({ title: 'Обработка' })
const api = useGamesApi()
const route = useRoute()
const { snapshot, connectionError, starting, startError, start, revision } = useProcessing()
const run = computed(() => snapshot.value?.run)
const notice = computed(() => run.value ? runNotice(run.value) : null)
const workers = computed(() => snapshot.value?.workers ?? [])
const activeWorkers = computed(() => workers.value.filter(worker => worker.status === 'running').length)
const collecting = computed(() => runIsCollecting(run.value))
const plannedTime = computed(() => {
  const next = snapshot.value?.next_run_at
  return next ? formatRunTime(next) : null
})

const { data, status, refresh } = await useAsyncData(
  'recently-saved',
  (_, { signal }) => api.games({ q: '', platform: '', sort: 'updated', limit: 10 }, signal),
  { lazy: true },
)
const gamesByWorkerRef = computed(() => {
  const index = new Map(data.value?.items.map(game => [game.title, game]))
  for (const game of data.value?.items ?? []) index.set(game.slug, game)
  return index
})
const workerRows = computed(() => workers.value.map(worker => ({
  ...worker,
  savedGame: worker.game ? gamesByWorkerRef.value.get(worker.game) : undefined,
})))
const recent = computed(() => data.value?.items ?? [])

watch(revision, (current, previous) => {
  if (current && current !== previous) void refresh({ dedupe: 'defer' })
})

const gameLink = (slug: string) => ({
  path: gamePath(slug),
  query: { ...filterQuery(readFilters(route.query)), from: 'processing' },
})
const workerNames: Record<string, string> = {
  catalog: 'Карточки',
  critic_reviews: 'Отзывы критиков',
  user_reviews: 'Отзывы игроков',
  letsplay: 'Летсплеи',
}
</script>

<template>
  <div class="head"><h1>Обработка</h1></div>
  <div class="actions">
    <button class="primary" type="button" :disabled="starting || collecting || (!snapshot && !connectionError)" @click="start">
      {{ starting ? 'Запускаем…' : collecting ? 'Партия выполняется' : 'Запустить сейчас' }}
    </button>
    <small v-if="plannedTime">
      Следующий плановый запуск · <time :datetime="snapshot?.next_run_at ?? undefined">{{ plannedTime }}</time>, Екатеринбург (UTC+5)
    </small>
  </div>
  <p v-if="startError" class="notice" role="alert">Не удалось запустить обработку. Повторите попытку.</p>
  <p v-if="connectionError" class="notice" role="status">Не удалось обновить статус обработки. Переподключаемся…</p>
  <p v-else-if="!snapshot" class="meta" role="status">Загружаем статус обработки…</p>
  <div class="stats">
    <div class="stat"><span>Карточки сохранены</span><strong aria-live="polite">{{ run ? `${run.processed} / ${run.target}` : '—' }}</strong></div>
    <div class="stat"><span>Партия</span><strong>{{ run ? `№ ${run.id}` : '—' }}</strong></div>
    <div class="stat"><span>Воркеры в работе</span><strong>{{ snapshot ? activeWorkers : '—' }}</strong></div>
  </div>
  <progress v-if="run && run.target > 0" aria-label="Сохранено карточек" :value="run.processed" :max="run.target"></progress>
  <p v-if="run" class="meta">{{ statusLabel(run.status) }}</p>
  <p v-if="notice" class="notice" :role="run?.status === 'error' ? 'alert' : 'status'">{{ notice }}</p>
  <section class="detail-section">
    <h2>Воркеры</h2>
    <div v-if="workers.length" class="workers">
      <div v-for="worker in workerRows" :key="worker.name" class="worker">
        <strong>{{ Object.hasOwn(workerNames, worker.name) ? workerNames[worker.name] : worker.name }}</strong>
        <span>{{ statusLabel(worker.status) }}</span>
        <small v-if="worker.game">
          <NuxtLink v-if="worker.savedGame" :to="gameLink(worker.savedGame.slug)">
            {{ worker.savedGame.title }} ↗
          </NuxtLink>
          <template v-else>{{ worker.game }}</template>
        </small>
      </div>
    </div>
    <p v-else class="meta">{{ snapshot ? 'Нет данных о воркерах.' : 'Статус воркеров пока недоступен.' }}</p>
  </section>
  <section class="detail-section">
    <h2>Недавно сохранённые игры</h2>
    <div v-if="recent.length" class="related">
      <NuxtLink v-for="game in recent" :key="game.slug" :to="gameLink(game.slug)">{{ game.title }} ↗</NuxtLink>
    </div>
    <p v-else class="meta">
      {{ status === 'error' ? 'Не удалось загрузить список игр.' : status === 'success' ? 'Здесь появятся сохранённые карточки.' : 'Загружаем игры…' }}
    </p>
  </section>
</template>
