<script setup lang="ts">
import { filterQuery, readFilters } from '~/utils/catalogRoute'

provideProcessing()
const route = useRoute()
const monitoring = computed(() => route.path === '/processing')
const query = computed(() => filterQuery(readFilters(route.query)))
const catalog = computed(() => ({ path: '/', query: query.value }))
</script>

<template>
  <div class="wall">
    <div class="game-screen">
      <header class="topbar">
        <NuxtLink class="identity" :to="catalog">
          <span class="mark" aria-hidden="true"><i></i><i></i><i></i></span>Игроархив
        </NuxtLink>
        <div class="spacer"></div>
        <nav class="nav" aria-label="Разделы">
          <NuxtLink :to="catalog" :aria-current="monitoring ? undefined : 'page'">Каталог</NuxtLink>
          <NuxtLink :to="{ path: '/processing', query }" :aria-current="monitoring ? 'page' : undefined">Обработка</NuxtLink>
        </nav>
      </header>
      <main>
        <slot />
      </main>
    </div>
  </div>
</template>
