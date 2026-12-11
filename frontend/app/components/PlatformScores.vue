<script setup lang="ts">
import type { PlatformScore } from '~/api/contract'
import { formatScore } from '~/utils/display'
import { webUrl } from '~/utils/media'

const props = defineProps<{
  rating: number | null
  platforms: PlatformScore[]
  selectedPlatform: string
  sourceUrl: string | null
}>()

const platforms = computed(() => {
  const selected = props.selectedPlatform.trim().toLocaleLowerCase('ru')
  const priority = (entry: PlatformScore) => Number(entry.name.toLocaleLowerCase('ru') === selected)
  return selected ? [...props.platforms].sort((a, b) => priority(b) - priority(a)) : props.platforms
})
const source = computed(() => webUrl(props.sourceUrl)?.href)
</script>

<template>
  <section aria-label="Средняя оценка">
    <div class="overall-score">
      <strong class="score-value">{{ formatScore(rating) }}</strong>
      <div>
        <h2>Средняя оценка</h2>
        <span class="meta">{{ rating === null ? 'Пока нет опубликованных оценок' : 'По всем платформам · из 10' }}</span>
      </div>
    </div>
    <details class="score-breakdown">
      <summary>Оценки по платформам</summary>
      <p>Metascore делим на 10. Затем берём среднее всех доступных оценок критиков и игроков. Каждая оценка имеет одинаковый вес.</p>
      <table v-if="platforms.length" class="sheet">
        <thead>
          <tr>
            <th scope="col">Платформа</th>
            <th scope="col" class="number">Metascore / 100</th>
            <th scope="col" class="number">User Score / 10</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="entry in platforms" :key="entry.name">
            <th scope="row">{{ entry.name }}</th>
            <td class="number">
              {{ formatScore(entry.metascore, entry.metascore_error ? 'Сбой обновления' : 'Пока нет') }}
              <span v-if="entry.metascore_error && entry.metascore !== null" class="meta">Прежняя оценка</span>
            </td>
            <td class="number">
              {{ formatScore(entry.user_score, entry.user_score_error ? 'Сбой обновления' : 'Пока нет') }}
              <span v-if="entry.user_score_error && entry.user_score !== null" class="meta">Прежняя оценка</span>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-else>Данные по платформам пока отсутствуют.</p>
      <span v-if="source" class="meta"><a :href="source" target="_blank" rel="noopener noreferrer">Источник оценок ↗</a></span>
    </details>
  </section>
</template>
