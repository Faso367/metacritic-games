import type { InjectionKey } from 'vue'
import type { ProcessingStatus } from '~/api/contract'
import { useGamesApi } from '~/api/client'

const processingKey: InjectionKey<ReturnType<typeof provideProcessing>> = Symbol('processing')

export function provideProcessing() {
  const api = useGamesApi()
  const initial = useAsyncData('processing-status', (_, { signal }) => api.status(signal))
  const snapshot = shallowRef<ProcessingStatus>()
  const connectionError = ref(false)
  const starting = ref(false)
  const startError = ref(false)
  let currentPoll: AbortController | undefined

  watch(initial.data, value => {
    if (value) snapshot.value = value
  }, { immediate: true })
  watch(initial.error, value => { connectionError.value = !!value }, { immediate: true })

  async function poll() {
    if (currentPoll || starting.value || initial.pending.value) return
    const request = new AbortController()
    currentPoll = request
    try {
      const status = await api.status(request.signal)
      if (!request.signal.aborted) {
        snapshot.value = status
        connectionError.value = false
      }
    } catch {
      if (!request.signal.aborted) connectionError.value = true
    } finally {
      if (currentPoll === request) currentPoll = undefined
    }
  }

  async function start() {
    if (starting.value || initial.pending.value) return
    starting.value = true
    startError.value = false
    currentPoll?.abort()
    try {
      snapshot.value = await api.run()
      connectionError.value = false
    } catch {
      startError.value = true
    } finally {
      starting.value = false
    }
  }

  // A published card changes the run counter. Completion also allows the next run.
  const revision = computed(() => {
    if (connectionError.value || !snapshot.value) return null
    const run = snapshot.value.run
    return JSON.stringify([run?.id, run?.status, run?.processed, snapshot.value.workers])
  })

  usePolling(poll, 2_500)
  onUnmounted(() => currentPoll?.abort())

  const processing = { snapshot, connectionError, starting, startError, start, revision }
  provide(processingKey, processing)
  return processing
}

export function useProcessing() {
  return inject(processingKey)!
}
