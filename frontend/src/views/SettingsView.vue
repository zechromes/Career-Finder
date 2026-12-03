<!-- Bring-your-own keys (verified before they are stored) and the local caches. -->
<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute } from 'vue-router'
import { api } from '../stores/pipeline'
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
const drafts = reactive<Record<string, string>>({})
const appIds = reactive<Record<string, string>>({})
const caches = ref<CacheStatus[]>([])
const clearing = ref('')
const cacheMessage = ref<{ text: string; ok: boolean } | null>(null)
const busy = ref('')
const messages = reactive<Record<string, { text: string; ok: boolean }>>({})
const loadError = ref('')

onMounted(async () => {
  try {
    ;[keys.value, caches.value] = await Promise.all([
      api<KeyStatus[]>('/api/settings/keys'),
      api<CacheStatus[]>('/api/settings/cache'),
    ])
  } catch (cause) {
    loadError.value = (cause as Error).message
  }
})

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

async function send(provider: string, method: 'PUT' | 'DELETE') {
  busy.value = provider
  delete messages[provider]
  try {
    keys.value = await api<KeyStatus[]>(`/api/settings/keys/${provider}`, {
      method,
      ...(method === 'PUT' && {
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ api_key: drafts[provider] || '', app_id: appIds[provider] || '' }),
      }),
    })
    drafts[provider] = ''
    appIds[provider] = ''
    messages[provider] = {
      text: method === 'PUT' ? 'Key verified and saved.' : 'Saved key removed.',
      ok: true,
    }
  } catch (cause) {
    messages[provider] = { text: (cause as Error).message, ok: false }
  } finally {
    busy.value = ''
  }
}

function sourceText(item: KeyStatus) {
  if (item.source === 'settings') return `Saved here ${item.hint}`
  if (item.source === 'env') return `From .env ${item.hint}`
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
          provider before it is saved, and saved keys take priority over <code>.env</code>. Keys
          stay on this computer.
        </p>
        <form
          v-for="item in keys"
          :key="item.provider"
          class="panel space-y-4"
          :aria-labelledby="`key-${item.provider}-title`"
          @submit.prevent="send(item.provider, 'PUT')"
        >
          <div class="flex flex-wrap items-center justify-between gap-3">
            <h3 :id="`key-${item.provider}-title`" class="text-xl font-bold">{{ item.label }}</h3>
            <span
              class="chip"
              :class="{
                'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300': !item.source,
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
                item.source ? 'Enter with a new key to replace it' : 'Paste your app ID'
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
              :placeholder="item.source ? 'Enter a new key to replace it' : 'Paste your key'"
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
              v-if="item.source === 'settings'"
              type="button"
              class="btn-secondary"
              :disabled="busy !== ''"
              @click="send(item.provider, 'DELETE')"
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
        <ul class="divide-y divide-slate-200 dark:divide-slate-700">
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
