<script setup lang="ts">
import { webUrl } from '~/utils/media'

const props = defineProps<{ url: string | null, eager?: boolean }>()
const failed = ref(false)
const source = computed(() => {
  const url = webUrl(props.url)
  return url && url.protocol === 'https:' ? url.href : undefined
})

watch(source, () => { failed.value = false })
</script>

<template>
  <img
    v-if="source && !failed"
    class="art"
    :src="source"
    alt=""
    referrerpolicy="no-referrer"
    :loading="eager ? 'eager' : 'lazy'"
    decoding="async"
    @error="failed = true"
  >
  <div v-else class="art art-placeholder" role="img" aria-label="Нет обложки"></div>
</template>
