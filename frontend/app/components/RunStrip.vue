<script setup lang="ts">
import type { LocationQueryRaw } from 'vue-router'

defineProps<{ query: LocationQueryRaw }>()
const { snapshot, connectionError } = useProcessing()
const label = computed(() => {
  if (connectionError.value) return 'Статус обработки недоступен'
  if (!snapshot.value) return 'Загружаем статус обработки…'

  const run = snapshot.value.run
  if (!run) return 'Сбор ожидает запуска'
  const progress = `Сохранено ${run.processed} из ${run.target} карточек`
  if (run.status === 'error') return `${progress} · Партия остановлена`
  if (run.status === 'completed') return `${progress} · Партия завершена`
  return progress
})
</script>

<template>
  <NuxtLink class="run-strip" :to="{ path: '/processing', query }">
    <span class="pulse" :class="{ 'pulse-muted': connectionError }" aria-hidden="true"></span>
    <strong>{{ label }}</strong>
    <span class="more">Ход обработки ↗</span>
  </NuxtLink>
</template>
