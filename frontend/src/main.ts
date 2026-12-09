// Initialize the application and its shared plugins before mounting the interface.
import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import { router } from './router'
import './style.css'
// Enable optional mocks before mounting the Vue application.
async function start() {
  if (import.meta.env.VITE_MOCK_API === 'true') {
    const { worker } = await import('./mocks/browser')
    await worker.start({ onUnhandledRequest: 'bypass' })
  }
  // Fresh opens start at home; browser refreshes preserve the current route.
  // Standalone pages (eval, settings) also open directly from a link.
  const app = createApp(App).use(createPinia()).use(router)
  await router.isReady()
  const navigation = performance.getEntriesByType('navigation')[0] as
    | PerformanceNavigationTiming
    | undefined
  const path = router.currentRoute.value.path
  if (
    navigation?.type !== 'reload' &&
    !['/', '/eval'].includes(path) &&
    !/^\/settings(\/|$)/.test(path)
  ) {
    await router.replace('/')
  }
  app.mount('#app')
}
void start()
