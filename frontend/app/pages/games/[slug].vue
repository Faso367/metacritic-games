<script setup lang="ts">
import { useGamesApi } from '~/api/client'
import { filterQuery, gamePath, readFilters } from '~/utils/catalogRoute'
import { letsplayMessage, responseStatus, reviewMessage } from '~/utils/display'

definePageMeta({ key: route => route.path })
const route = useRoute()
const router = useRouter()
const api = useGamesApi()
const slug = String(route.params.slug)
const filters = computed(() => readFilters(route.query))
const fromProcessing = computed(() => route.query.from === 'processing')
const catalogQuery = computed(() => filterQuery(filters.value))
const context = computed(() => ({ ...catalogQuery.value, from: fromProcessing.value ? 'processing' : undefined }))
const backPath = ref<string>()
onMounted(() => {
  const previous = router.options.history.state.back
  if (typeof previous === 'string' && previous.startsWith('/games/')) backPath.value = previous
})

const activeVideo = ref<'trailer' | 'letsplay' | null>(null)
const { data, error, status, refresh } = await useAsyncData(
  `game:${slug}`,
  (_, { signal }) => api.game(slug, signal),
  { lazy: true },
)
const game = shallowRef(data.value)
watch(data, value => { if (value) game.value = value })

const missing = computed(() => responseStatus(error.value) === 404)
if (import.meta.server && error.value) {
  setResponseStatus(missing.value ? 404 : 502)
}

useHead({ title: computed(() => game.value?.title ?? 'Карточка игры') })
usePolling(() => {
  const current = game.value
  if (current && !missing.value && (
    current.critic_review_status === 'pending' ||
    current.user_review_status === 'pending' ||
    current.letsplay?.status === 'pending'
  )) {
    void refresh({ dedupe: 'defer' })
  }
}, 5_000)
</script>

<template>
  <a v-if="backPath" class="back" :href="backPath" @click.left.exact.prevent="router.back()">← Предыдущая карточка</a>
  <NuxtLink v-else-if="fromProcessing" class="back" :to="{ path: '/processing', query: catalogQuery }">← К обработке</NuxtLink>
  <NuxtLink v-else class="back" :to="{ path: '/', query: catalogQuery }">← Вернуться в каталог</NuxtLink>
  <article v-if="game && !missing">
    <header class="game-heading">
      <div>
        <h1>{{ game.title }}</h1>
        <span v-if="game.developer" class="meta">{{ game.developer }}</span>
      </div>
    </header>
    <GameVideo
      kind="trailer"
      :url="game.video_url"
      :cover="game.cover_url"
      :title="`Видео игры ${game.title}`"
      :active="activeVideo === 'trailer'"
      @open="activeVideo = 'trailer'"
      @close="activeVideo = null"
    />
    <p class="game-description">{{ game.description ?? 'Описание пока отсутствует.' }}</p>
    <PlatformScores
      :rating="game.rating"
      :platforms="game.platforms"
      :selected-platform="filters.platform"
      :source-url="game.source_url"
    />
    <section class="detail-section review-cols" aria-label="Резюме отзывов">
      <div>
        <span class="meta">Резюме отзывов</span>
        <h2>Критики</h2>
        <p>{{ game.critic_summary ?? reviewMessage(game.critic_review_status) }}</p>
        <p v-if="game.critic_summary && game.critic_review_status === 'error'" class="meta">Не удалось обновить резюме.</p>
      </div>
      <div>
        <span class="meta">Резюме отзывов</span>
        <h2>Игроки</h2>
        <p>{{ game.user_summary ?? reviewMessage(game.user_review_status) }}</p>
        <p v-if="game.user_summary && game.user_review_status === 'error'" class="meta">Не удалось обновить резюме.</p>
      </div>
    </section>
    <section class="detail-section video">
      <h2>Летсплей</h2>
      <p v-if="game.letsplay?.summary">{{ game.letsplay.summary }}</p>
      <p v-if="!game.letsplay?.summary || game.letsplay.status === 'error'" :class="{ meta: !!game.letsplay?.summary }">
        {{ letsplayMessage(game.letsplay?.status) }}
      </p>
      <GameVideo
        kind="letsplay"
        :url="game.letsplay?.url ?? null"
        :title="game.letsplay?.title ?? `Летсплей ${game.title}`"
        :active="activeVideo === 'letsplay'"
        @open="activeVideo = 'letsplay'"
        @close="activeVideo = null"
      />
    </section>
    <section class="detail-section">
      <h2>Похожие игры</h2>
      <div v-if="game.related.length" class="related">
        <NuxtLink v-for="related in game.related" :key="related.slug" :to="{ path: gamePath(related.slug), query: context }">
          {{ related.title }} →
        </NuxtLink>
      </div>
      <p v-else class="meta">В каталоге пока нет похожих игр.</p>
    </section>
  </article>
  <div v-else-if="missing" class="empty" role="status">Игра не найдена.</div>
  <div v-else-if="status === 'error'" class="empty" role="alert">
    Не удалось загрузить карточку.
    <button class="reveal" type="button" @click="refresh()">Повторить</button>
  </div>
  <div v-else class="empty" role="status">Загружаем карточку…</div>
</template>
