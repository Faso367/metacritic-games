<script setup lang="ts">
import { useGamesApi } from '~/api/client'
import { filterQuery, readFilters } from '~/utils/catalogRoute'
import { gameCount } from '~/utils/display'

useHead({ title: 'Каталог игр' })
const route = useRoute()
const router = useRouter()
const api = useGamesApi()
const { revision } = useProcessing()
const filters = computed(() => readFilters(route.query))
const query = computed(() => filterQuery(filters.value))
const search = ref(filters.value.q)
let debounce: ReturnType<typeof setTimeout>

watch(() => filters.value.q, q => { search.value = q })

function apply(update: Partial<typeof filters.value>) {
  clearTimeout(debounce)
  return router.replace({ path: '/', query: filterQuery({ ...filters.value, q: search.value.trim(), ...update }) })
}

function searchFor(value: string) {
  search.value = value
  clearTimeout(debounce)
  debounce = setTimeout(() => { void apply({}) }, 250)
}

function reset() {
  search.value = ''
  return apply({ platform: '', sort: 'rating' })
}

onBeforeRouteLeave(() => clearTimeout(debounce))
onUnmounted(() => clearTimeout(debounce))

const key = computed(() => `catalog:${JSON.stringify(filters.value)}`)
const { data, status, refresh } = await useAsyncData(key, (_, { signal }) => api.games(filters.value, signal), { lazy: true })
const platforms = ref(data.value?.platforms ?? [])
watch(data, value => {
  if (value) platforms.value = value.platforms
})
watch(revision, (current, previous) => {
  if (current && current !== previous) void refresh({ dedupe: 'defer' })
})
</script>

<template>
  <div class="head">
    <h1>Каталог игр</h1>
    <span v-if="data" class="count">{{ gameCount(data.items.length) }}</span>
  </div>
  <RunStrip :query="query" />
  <CatalogFilters
    :query="search"
    :platform="filters.platform"
    :sort="filters.sort"
    :platforms="platforms"
    @update:query="searchFor"
    @update:platform="apply({ platform: $event })"
    @update:sort="apply({ sort: $event })"
  />
  <section aria-label="Результаты поиска" :aria-busy="status === 'pending'">
    <div v-if="status === 'error'" class="empty" role="alert">
      Не удалось загрузить каталог.
      <button class="reveal" type="button" @click="refresh()">Повторить</button>
    </div>
    <div v-else-if="data?.items.length" class="tiles">
      <GameTile
        v-for="game in data.items"
        :key="game.slug"
        :game="game"
        :platform="filters.platform"
        :query="query"
      />
    </div>
    <div v-else-if="status === 'pending' || status === 'idle'" class="empty" role="status">Загружаем игры…</div>
    <div v-else class="empty">
      {{ filters.q || filters.platform ? 'Игры по этому запросу не найдены.' : 'В каталоге пока нет игр.' }}
      <button v-if="filters.q || filters.platform" class="reveal" type="button" @click="reset">Сбросить фильтры</button>
    </div>
  </section>
</template>
