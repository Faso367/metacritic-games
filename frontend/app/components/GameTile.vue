<script setup lang="ts">
import type { LocationQueryRaw } from 'vue-router'
import type { Game } from '~/api/contract'
import { gamePath } from '~/utils/catalogRoute'
import { catalogScoreLabel, formatScore } from '~/utils/display'

defineProps<{
  game: Game
  platform: string
  query: LocationQueryRaw
}>()
</script>

<template>
  <NuxtLink
    class="tile"
    :to="{ path: gamePath(game.slug), query }"
    :aria-label="`Открыть ${game.title}`"
    :prefetch="false"
  >
    <GameCover :url="game.cover_url" />
    <span class="tile-copy">
      <span>
        <strong class="game-name">{{ game.title }}</strong>
        <span class="meta">{{ [game.developer, catalogScoreLabel(game, platform)].filter(Boolean).join(' · ') }}</span>
      </span>
      <span class="rating" :aria-label="game.catalog_score === null ? 'Нет Metascore' : `Metascore ${formatScore(game.catalog_score)} из 100`">
        {{ formatScore(game.catalog_score) }}
      </span>
    </span>
  </NuxtLink>
</template>
