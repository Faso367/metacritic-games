<script setup lang="ts">
import type { CatalogSort } from '~/api/contract'

defineProps<{ platforms: string[] }>()
const query = defineModel<string>('query', { required: true })
const platform = defineModel<string>('platform', { required: true })
const sort = defineModel<CatalogSort>('sort', { required: true })
</script>

<template>
  <div class="filters">
    <label class="field search-field">
      <span class="glass" aria-hidden="true"></span>
      <input v-model="query" type="search" aria-label="Поиск по названию" placeholder="Найти игру">
    </label>
    <label class="field">
      <select v-model="platform" aria-label="Платформа">
        <option value="">Все платформы</option>
        <option v-if="platform && !platforms.includes(platform)" :value="platform">{{ platform }}</option>
        <option v-for="name in platforms" :key="name" :value="name">{{ name }}</option>
      </select>
    </label>
    <label class="field">
      <select v-model="sort" aria-label="Сортировка">
        <option value="rating">По рейтингу ↓</option>
        <option value="title">По названию</option>
      </select>
    </label>
  </div>
</template>
