<!-- Bring-your-own keys (verified before they are stored) and the local caches. -->
<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute } from 'vue-router'
import { api } from '../stores/pipeline'
import { loadKeys, removeKeys, saveKeys } from '../utils/keyVault'
import type { components } from '../types/api'

const route = useRoute()
// Plain /settings opens the keys section.
const section = computed(() => (route.params.section === 'cache' ? 'cache' : 'keys'))
const menu = [
  { id: 'keys', label: 'Bring your own keys' },
  { id: 'cache', label: 'Cache' },
]

type KeyStatus = components['schemas']['ApiKeyStatus']
type CacheStatus = components['schemas']['CacheStatus']
const keys = ref<KeyStatus[]>([])
const browserKeys = ref<Record<string, string>>({})
const drafts = reactive<Record<string, string>>({})
const appIds = reactive<Record<string, string>>({})
const caches = ref<CacheStatus[]>([])
const clearing = ref('')
const cacheMessage = ref<{ text: string; ok: boolean } | null>(null)
const busy = ref('')
const messages = reactive<Record<string, { text: string; ok: boolean }>>({})
const loadError = ref('')
// Caches are operator-only: locked until this browser holds the server's ADMIN_TOKEN.
const cacheLocked = ref(false)
const operatorToken = ref('')
const unlocking = ref(false)

// Load caches separately, so a visitor's locked cache section doesn't hide the keys section.
async function loadCaches() {
  try {
    caches.value = await api<CacheStatus[]>('/api/settings/cache')
    cacheLocked.value = false
    return true
  } catch (cause) {
    if ((cause as Error & { status?: number }).status !== 403) throw cause
    cacheLocked.value = true
    return false
  }
}

onMounted(async () => {
  try {
    ;[keys.value, browserKeys.value] = await Promise.all([
      api<KeyStatus[]>('/api/settings/keys'),
      loadKeys(),
    ])
    await loadCaches()
  } catch (cause) {
    loadError.value = (cause as Error).message
  }
})

// Keep the operator token with the API keys (sent as X-Key-ADMIN-TOKEN), then try again.
async function unlock() {
  unlocking.value = true
  cacheMessage.value = null
  try {
    await saveKeys({ ADMIN_TOKEN: operatorToken.value.trim() })
    if (await loadCaches()) {
      operatorToken.value = ''
      cacheMessage.value = { text: 'Operator access unlocked in this browser.', ok: true }
    } else {
      await removeKeys(['ADMIN_TOKEN'])
      cacheMessage.value = { text: 'That operator token was not accepted.', ok: false }
    }
  } catch (cause) {
    cacheMessage.value = { text: (cause as Error).message, ok: false }
  } finally {
    browserKeys.value = await loadKeys()
    unlocking.value = false
  }
}

async function forgetOperatorToken() {
  await removeKeys(['ADMIN_TOKEN'])
  browserKeys.value = await loadKeys()
  caches.value = []
  cacheLocked.value = true
  cacheMessage.value = { text: 'Operator token removed from this browser.', ok: true }
}

async function clearCache(name: string) {
  clearing.value = name || 'all'
  cacheMessage.value = null
  try {
    caches.value = await api<CacheStatus[]>(`/api/settings/cache${name ? `/${name}` : ''}`, {
      method: 'DELETE',
    })
    cacheMessage.value = { text: name ? 'Cache cleared.' : 'All caches cleared.', ok: true }
  } catch (cause) {
    cacheMessage.value = { text: (cause as Error).message, ok: false }
  } finally {
    clearing.value = ''
  }
}

function size(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 ** 2).toFixed(1)} MB`
}

// The server only checks a key; it is stored encrypted in this browser, never on the server.
async function send(item: KeyStatus, action: 'save' | 'remove') {
  const provider = item.provider
  busy.value = provider
  delete messages[provider]
  try {
    if (action === 'save') {
      const key = drafts[provider]?.trim() || ''
      const appId = appIds[provider]?.trim() || ''
      await api(`/api/settings/keys/${provider}/verify`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ api_key: key, app_id: appId }),
      })
      // Variables are in the server's order: Adzuna's app ID first, then its key.
      await saveKeys(
        Object.fromEntries(
          item.variables.map((name, i) => [name, i === item.variables.length - 1 ? key : appId]),
        ),
      )
      drafts[provider] = ''
      appIds[provider] = ''
    } else {
      await removeKeys(item.variables)
    }
    browserKeys.value = await loadKeys()
    messages[provider] = {
      text:
        action === 'save'
          ? 'Key verified and saved in this browser.'
          : 'Key removed from this browser.',
      ok: true,
    }
  } catch (cause) {
    messages[provider] = { text: (cause as Error).message, ok: false }
  } finally {
    busy.value = ''
  }
}

// Last variable is the secret key itself (Adzuna's first is its app ID).
function browserKey(item: KeyStatus) {
  return item.variables.every((name) => browserKeys.value[name])
    ? browserKeys.value[item.variables[item.variables.length - 1]]
    : ''
}

function sourceText(item: KeyStatus) {
  const key = browserKey(item)
  if (key) return `Saved in this browser${key.length >= 12 ? ` …${key.slice(-4)}` : ''}`
  if (item.source === 'env') return `From server .env ${item.hint}`
  return 'Not set'
}
</script>

<template>
  <div class="mx-auto max-w-5xl space-y-6">
    <header class="space-y-2">
      <h1 class="text-3xl font-bold">Settings</h1>
    </header>
    <p v-if="loadError" role="alert" class="panel text-rose-800 dark:text-rose-200">
      {{ loadError }}
    </p>
    <div class="grid gap-6 md:grid-cols-[12rem_minmax(0,1fr)]">
      <nav aria-label="Settings sections" class="md:sticky md:top-6 md:self-start">
        <ul class="flex gap-2 overflow-x-auto md:flex-col">
          <li v-for="item in menu" :key="item.id">
            <RouterLink
              :to="`/settings/${item.id}`"
              :aria-current="section === item.id ? 'page' : undefined"
              class="block whitespace-nowrap rounded-lg px-3 py-2 font-medium text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800"
              :class="{
                'bg-slate-100 text-slate-900 dark:bg-slate-800 dark:text-white':
                  section === item.id,
              }"
            >
              {{ item.label }}
            </RouterLink>
          </li>
        </ul>
      </nav>
      <section v-if="section === 'keys'" aria-labelledby="byok-title" class="space-y-4">
        <h2 id="byok-title" class="text-2xl font-bold">Bring your own keys</h2>
        <p class="text-slate-600 dark:text-slate-300">
          Keys for the model providers and the paid job boards. Each key is checked with its
          provider, then saved encrypted in this browser only. It is sent with your requests and
          never stored on the server. Your keys take priority over the server's <code>.env</code>.
        </p>
        <form
          v-for="item in keys"
          :key="item.provider"
          class="panel space-y-4"
          :aria-labelledby="`key-${item.provider}-title`"
          @submit.prevent="send(item, 'save')"
        >
          <div class="flex flex-wrap items-center justify-between gap-3">
            <h3 :id="`key-${item.provider}-title`" class="text-xl font-bold">{{ item.label }}</h3>
            <span
              class="chip"
              :class="{
                'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300':
                  !item.source && !browserKey(item),
              }"
            >
              {{ sourceText(item) }}
            </span>
          </div>
          <template v-if="item.needs_app_id">
            <label :for="`app-${item.provider}`" class="field-label">App ID</label>
            <input
              :id="`app-${item.provider}`"
              v-model="appIds[item.provider]"
              autocomplete="off"
              spellcheck="false"
              class="field w-full"
              :placeholder="
                browserKey(item) ? 'Enter with a new key to replace it' : 'Paste your app ID'
              "
            />
          </template>
          <label :for="`key-${item.provider}`" class="field-label">API key</label>
          <div class="flex flex-wrap gap-3">
            <input
              :id="`key-${item.provider}`"
              v-model="drafts[item.provider]"
              type="password"
              autocomplete="off"
              spellcheck="false"
              class="field min-w-0 flex-1"
              :placeholder="browserKey(item) ? 'Enter a new key to replace it' : 'Paste your key'"
            />
            <button
              class="btn-primary"
              :disabled="
                busy !== '' ||
                !drafts[item.provider]?.trim() ||
                (item.needs_app_id && !appIds[item.provider]?.trim())
              "
              :aria-busy="busy === item.provider"
            >
              {{ busy === item.provider ? 'Verifying…' : 'Verify & save' }}
            </button>
            <button
              v-if="browserKey(item)"
              type="button"
              class="btn-secondary"
              :disabled="busy !== ''"
              @click="send(item, 'remove')"
            >
              Remove
            </button>
          </div>
          <p
            v-if="messages[item.provider]"
            role="status"
            class="text-sm"
            :class="
              messages[item.provider].ok
                ? 'text-emerald-700 dark:text-emerald-300'
                : 'text-rose-700 dark:text-rose-300'
            "
          >
            {{ messages[item.provider].text }}
          </p>
        </form>
      </section>
      <section v-else aria-labelledby="cache-title" class="panel space-y-4">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <h2 id="cache-title" class="text-2xl font-bold">Cache</h2>
          <button
            v-if="!cacheLocked"
            type="button"
            class="btn-secondary"
            :disabled="clearing !== '' || caches.every((item) => !item.files)"
            :aria-busy="clearing === 'all'"
            @click="clearCache('')"
          >
            {{ clearing === 'all' ? 'Clearing…' : 'Clear all' }}
          </button>
        </div>
        <p class="text-slate-600 dark:text-slate-300">
          Saved copies that make repeat searches faster and cheaper. Clearing one is safe: it is
          rebuilt on the next search, which may then take longer and make more paid calls. Profiles
          and saved searches are not affected.
        </p>
        <form v-if="cacheLocked" class="space-y-3" @submit.prevent="unlock">
          <p class="text-slate-600 dark:text-slate-300">
            Caches and the pipeline playground are for the server's operator. Enter the operator
            token (<code>ADMIN_TOKEN</code> on the server) to unlock them in this browser.
          </p>
          <label for="operator-token" class="field-label">Operator token</label>
          <div class="flex flex-wrap gap-3">
            <input
              id="operator-token"
              v-model="operatorToken"
              type="password"
              autocomplete="off"
              spellcheck="false"
              class="field min-w-0 flex-1"
            />
            <button
              class="btn-primary"
              :disabled="unlocking || !operatorToken.trim()"
              :aria-busy="unlocking"
            >
              {{ unlocking ? 'Checking…' : 'Unlock' }}
            </button>
          </div>
        </form>
        <button
          v-else-if="browserKeys.ADMIN_TOKEN"
          type="button"
          class="btn-secondary"
          @click="forgetOperatorToken"
        >
          Forget operator token
        </button>
        <ul v-if="!cacheLocked" class="divide-y divide-slate-200 dark:divide-slate-700">
          <li
            v-for="item in caches"
            :key="item.name"
            class="flex flex-wrap items-center justify-between gap-3 py-3"
          >
            <div>
              <p class="font-medium">{{ item.label }}</p>
              <p class="text-sm text-slate-600 dark:text-slate-300">
                {{ item.files }} {{ item.files === 1 ? 'file' : 'files' }} · {{ size(item.bytes) }}
              </p>
            </div>
            <button
              type="button"
              class="btn-secondary"
              :disabled="clearing !== '' || !item.files"
              :aria-busy="clearing === item.name"
              :aria-label="`Clear ${item.label}`"
              @click="clearCache(item.name)"
            >
              {{ clearing === item.name ? 'Clearing…' : 'Clear' }}
            </button>
          </li>
        </ul>
        <p
          v-if="cacheMessage"
          role="status"
          class="text-sm"
          :class="
            cacheMessage.ok
              ? 'text-emerald-700 dark:text-emerald-300'
              : 'text-rose-700 dark:text-rose-300'
          "
        >
          {{ cacheMessage.text }}
        </p>
      </section>
    </div>
  </div>
</template>
