<script setup lang="ts">
import { videoSource } from '~/utils/media'

const props = defineProps<{
  kind: 'trailer' | 'letsplay'
  url: string | null
  title: string
  cover?: string | null
  active: boolean
}>()
const emit = defineEmits<{ open: [], close: [] }>()

const source = computed(() => videoSource(props.url, props.kind === 'letsplay'))
const trailer = computed(() => props.kind === 'trailer')
const showPlayer = computed(() => props.active && !!source.value?.embed)
const openButton = useTemplateRef('openButton')
const closeButton = useTemplateRef('closeButton')

async function open() {
  emit('open')
  await nextTick()
  closeButton.value?.focus({ preventScroll: true })
}

async function close() {
  emit('close')
  await nextTick()
  openButton.value?.focus({ preventScroll: true })
}
</script>

<template>
  <div v-if="showPlayer && source" class="active-player">
    <iframe
      class="player-frame"
      :src="source.embed ?? undefined"
      :title="title"
      sandbox="allow-scripts allow-same-origin allow-presentation"
      allow="autoplay; fullscreen; encrypted-media; picture-in-picture"
      referrerpolicy="strict-origin-when-cross-origin"
      allowfullscreen
    ></iframe>
    <div class="player-tools">
      <button ref="closeButton" type="button" @click="close">{{ trailer ? '← К обложке' : '← Свернуть плеер' }}</button>
      <a :href="source.href" target="_blank" rel="noopener noreferrer">{{ source.externalLabel }}</a>
    </div>
  </div>
  <div v-else-if="trailer || source" :class="trailer ? ['game-cover', { 'video-poster': source }] : 'letsplay-preview'">
    <GameCover v-if="trailer" :url="cover ?? null" eager />
    <div v-else class="play-caption">{{ title }}</div>
    <button
      v-if="source?.embed"
      ref="openButton"
      type="button"
      class="watch-button"
      @click="open"
    >
      <span class="play-icon" aria-hidden="true"></span>
      {{ trailer ? 'Смотреть видео' : 'Смотреть летсплей' }}
    </button>
    <a v-else-if="source" class="watch-button" :href="source.href" target="_blank" rel="noopener noreferrer">
      <span class="play-icon" aria-hidden="true"></span>{{ source.externalLabel }}
    </a>
  </div>
</template>
