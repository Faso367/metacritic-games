export default defineNuxtConfig({
  css: ['~/assets/wall.css'],
  compatibilityDate: '2026-12-09',
  telemetry: false,
  typescript: { strict: true },
  runtimeConfig: {
    apiBase: 'http://127.0.0.1:8000',
  },
  app: {
    head: {
      htmlAttrs: { lang: 'ru' },
      title: 'Игроархив',
      titleTemplate: '%s — Игроархив',
    },
  },
})
