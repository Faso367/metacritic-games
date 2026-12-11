export function usePolling(action: () => void, interval: number) {
  let timer: ReturnType<typeof setInterval> | undefined

  const stop = () => {
    if (timer !== undefined) {
      clearInterval(timer)
      timer = undefined
    }
  }
  const restart = () => {
    stop()
    timer = setInterval(action, interval)
  }
  const onVisibilityChange = () => {
    if (document.hidden) {
      stop()
    } else {
      action()
      restart()
    }
  }

  onMounted(() => {
    if (!document.hidden) restart()
    document.addEventListener('visibilitychange', onVisibilityChange)
  })
  onUnmounted(() => {
    stop()
    document.removeEventListener('visibilitychange', onVisibilityChange)
  })
}
