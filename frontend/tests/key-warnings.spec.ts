// Check key warnings: boards and models without a key are flagged before a search, and a
// saved key the provider now rejects is flagged in Settings.
import { beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'

const api = vi.fn()
vi.mock('../src/stores/pipeline', () => ({ api: (...args: unknown[]) => api(...args) }))
const saved: Record<string, string> = {}
vi.mock('../src/utils/keyVault', () => ({
  loadKeys: async () => ({ ...saved }),
  saveKeys: vi.fn(),
  removeKeys: vi.fn(),
}))
vi.mock('vue-router', () => ({ useRoute: () => ({ params: { section: 'keys' } }) }))

import ProfileReview from '../src/components/ProfileReview.vue'
import SettingsView from '../src/views/SettingsView.vue'
import { useProfileStore } from '../src/stores/profile'

const status = (provider: string, variables: string[], source: string | null = null) => ({
  provider,
  label: provider,
  source,
  needs_app_id: variables.length === 2,
  variables,
  hint: '',
})
const statuses = [
  status('openai', ['OPENAI_API_KEY']),
  status('anthropic', ['ANTHROPIC_API_KEY'], 'env'),
  status('google', ['GOOGLE_API_KEY']),
  status('serpapi', ['SERPAPI_API_KEY']),
  status('adzuna', ['ADZUNA_APP_ID', 'ADZUNA_APP_KEY']),
]
const models = [
  { value: 'claude', label: 'Claude', model_id: 'c' },
  { value: 'gpt', label: 'GPT', model_id: 'g' },
]

beforeEach(() => {
  setActivePinia(createPinia())
  api.mockReset()
  for (const name of Object.keys(saved)) delete saved[name]
})

function review() {
  return mount(ProfileReview, {
    props: { models, searchOnly: true },
    global: {
      stubs: { LocationInput: true, ChipInput: true, ProfileTimeline: true, RouterLink: RouterLinkStub },
    },
  })
}

it('warns about checked boards and models with no key in the browser or .env', async () => {
  api.mockResolvedValue(statuses)
  saved.ADZUNA_APP_ID = 'id'
  saved.ADZUNA_APP_KEY = 'key-in-browser'
  useProfileStore().preferences.platforms = ['linkedin', 'google', 'adzuna']
  const wrapper = review()
  await flushPromises()
  const text = wrapper.text()
  expect(text).toContain('No API key for Google (SerpApi), so this board will be skipped.')
  // Adzuna's key is in this browser; board labels are lower case, so 'Adzuna' only appears in a warning.
  expect(text).not.toContain('Adzuna')
  expect(text).toContain('GPT (no API key, skipped)')
  expect(text).not.toContain('Claude (no API key')
  expect(text).not.toContain('No evaluation model has an API key')
})

it('warns when no evaluation model has a key, and stays quiet if status cannot load', async () => {
  api.mockResolvedValue(statuses.map((item) => ({ ...item, source: null })))
  expect((await mounted()).text()).toContain("No evaluation model has an API key, so jobs can't be evaluated.")
  api.mockRejectedValue(new Error('offline'))
  expect((await mounted()).text()).not.toContain('API key')
})

async function mounted() {
  useProfileStore().preferences.platforms = ['google']
  const wrapper = review()
  await flushPromises()
  return wrapper
}

it('re-checks saved keys on open and flags one the provider rejects', async () => {
  saved.OPENAI_API_KEY = 'sk-revoked-0000'
  saved.SERPAPI_API_KEY = 'serp-still-good'
  api.mockImplementation(async (path: string) => {
    if (path === '/api/settings/keys') return statuses
    if (path === '/api/settings/cache') return []
    if (path.includes('/openai/')) throw Object.assign(new Error('rejected'), { status: 422 })
    return null
  })
  const wrapper = mount(SettingsView)
  await flushPromises()
  const text = wrapper.text()
  expect(text).toContain('Rejected by the provider: replace it')
  expect(text).toContain('Saved in this browser …good')
  expect(text).toContain('Not set: this provider is skipped')
  const verified = api.mock.calls.filter(([path]) => String(path).endsWith('/verify'))
  expect(verified.map(([path]) => path).sort()).toEqual([
    '/api/settings/keys/openai/verify',
    '/api/settings/keys/serpapi/verify',
  ])
})

it('opens a how-to dialog for a provider from the info button beside its key field', async () => {
  api.mockImplementation(async (path: string) => (path === '/api/settings/keys' ? statuses : []))
  const showModal = vi.fn()
  HTMLDialogElement.prototype.showModal = showModal // jsdom has no modal dialogs
  const wrapper = mount(SettingsView, { global: { stubs: { teleport: true } } })
  await flushPromises()
  expect(wrapper.findAll('button[aria-label^="How to get your"]')).toHaveLength(statuses.length)
  await wrapper.get('button[aria-label="How to get your adzuna key"]').trigger('click')
  await flushPromises()
  expect(showModal).toHaveBeenCalledOnce()
  const dialog = wrapper.get('dialog')
  expect(dialog.text()).toContain('Application ID into App ID')
  expect(dialog.get('a').attributes()).toMatchObject({
    href: 'https://developer.adzuna.com/',
    target: '_blank',
    rel: 'noopener noreferrer',
  })
})
